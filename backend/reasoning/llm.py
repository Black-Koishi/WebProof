"""LLM 决策层：PageSnapshot + 目标 → 下一步 Action。

"""
import json

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.domain.contracts import Action, PageSnapshot
from backend.reasoning.judgment import SemanticJudgment, VisualJudgment
from backend.reasoning.model_calls import StructuredOutputError, invoke_structured
from backend.reasoning.prompts import (
    SEMANTIC_JUDGE_PROMPT,
    SYSTEM_PROMPT,
    VISUAL_DECISION_PROMPT,
    VISION_PROMPT,
)

load_dotenv()

_llm_cache: dict = {}


def _parse_json_response(content: str) -> dict | list:
    """去掉 markdown 代码块包裹后解析 JSON。

    Args:
        content: 需要解析或发送的原始内容。

    Returns:
        解析得到的 JSON 对象或数组。
    """
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content)


def get_llm():
    """按本地设置创建（并缓存）Agent LLM；数据库配置优先、环境变量回退。

    客户端按 base_url 自动选择：Anthropic 原生接口用 ChatAnthropic，
    其余（DeepSeek/硅基流动等 OpenAI 兼容）用 ChatOpenAI。

    Returns:
        已按本地设置创建并缓存的 Agent 模型客户端。
    """
    from backend.services.settings_service import build_client, get_effective_config
    cfg = get_effective_config("agent")
    model = cfg.get("model_name") or ""
    base_url = cfg.get("base_url") or None
    api_key = cfg.get("api_key") or ""
    if not model or not api_key:
        raise RuntimeError("Agent 模型尚未配置")
    key = (model, base_url, api_key)
    if key not in _llm_cache:
        _llm_cache[key] = build_client(
            "agent", model_name=model, base_url=base_url or "",
            api_key=api_key,
        )
    return _llm_cache[key]




def decide(
    snapshot: PageSnapshot,
    goal: str,
    history: list | None = None,
    prev_plan_progress: list | None = None,
    stall_count: int = 0,
    assertions: list | None = None,
    nav_hint: str = "",
    initial_summary: str = "",
    telemetry_sink=None,
) -> Action | None:
    """LLM 决策下一步 Action（含语义状态）；失败返回 None（调用方可回退规则 stub）。

    history：已执行步骤列表（RunStep）。prev_plan_progress：上轮子目标进展，
    供 LLM 在其基础上更新而非凭空重写（防止 plan 漂移）。
    stall_count：页面连续观察无变化的次数（停滞检测提示）。
    assertions：确定性校验——代码级辅助兜底，LLM 操作方向与 finish 自查依据。
    nav_hint：上次动作后页面 URL 变化的提示（导航已发生的显式信号）。
    initial_summary：初始状态锚点（第一次观察摘要，判断变化以此为准而非记忆）。

    Args:
        snapshot: 当前页面的结构化观察快照。
        goal: 测试执行需要完成的目标。
        history: 此前已经执行的动作历史。
        prev_plan_progress: 上一轮保存的执行计划进度。
        stall_count: 连续未产生有效页面变化的次数。
        assertions: 测试结束后执行的确定性校验。
        nav_hint: 根据最近页面变化生成的导航提示。
        initial_summary: 初始页面的简要观察。
        telemetry_sink: 接收模型调用指标的回调。

    Returns:
        下一步 Agent 动作；无需动作时返回 `None`。
    """
    history_text = ""
    if history:
        # 历史压缩：长任务下全量历史会干扰决策，只传最近 5 步详细记录
        recent = history[-5:]
        lines = [
            f"{h.seq}. {h.action} id={h.element_id} text={h.text} -> {h.status} | {h.reason}"
            for h in recent
        ]
        if len(history) > 5:
            lines.insert(0, f"（更早 {len(history) - 5} 步已省略，以下为最近 {len(recent)} 步）")
        history_text = "\n\n已执行动作历史：\n" + "\n".join(lines)
    plan_text = ""
    if prev_plan_progress:
        plan_text = (
            "\n\n上轮计划进展：\n"
            + json.dumps([p.model_dump() if hasattr(p, "model_dump") else p
                          for p in prev_plan_progress], ensure_ascii=False)
        )
    # 失败软提示：上一步失败必须让 LLM 看到失败详情并换策略（不靠 retry_count 数字）
    hint_text = ""
    if history:
        consecutive = 0
        for h in reversed(history):
            if h.status == "ok":
                break
            consecutive += 1
        if consecutive >= 2:
            hint_text = (
                f"\n\n⚠️ 已连续失败 {consecutive} 步（最近失败：{history[-1].reason}）。"
                "不要重复刚才的动作；基于当前快照重新评估页面状态，换一种策略。"
            )
        elif consecutive == 1:
            hint_text = (
                f"\n\n⚠️ 上一步执行失败：{history[-1].reason}。"
                "不要重复相同动作；先重新观察页面状态再决定下一步。"
            )
    if stall_count >= 5:
        hint_text += (
            f"\n\n⚠️ 页面连续 {stall_count} 次观察无变化，可能已停滞。"
            "不要重复刚才的动作；重新评估目标进展并换一种策略。"
            "若确认目标确实无法推进，finish 并如实报告（FAIL 或 REVIEW）。"
        )

    # 快照观察质量：viewport 优先——只给 LLM 视口内/附近的元素 + 页面概览，
    # 而不是整页全量（相关信息优先，非字符截断）。index 完整保留，仅显示裁剪。
    elements = snapshot.elements
    showing = [e for e in elements if e.viewport in ("in", "near")]
    hidden = len(elements) - len(showing)
    snapshot_view = snapshot.model_copy(update={"elements": showing})
    page_hint = ""
    info = snapshot.page_info or {}
    if info:
        parts = [
            f"交互元素 {info.get('interactive_total', len(elements))} 个",
            f"当前显示 {len(showing)} 个（视口及附近）",
        ]
        if hidden:
            parts.append(f"已隐藏 {hidden} 个视口外元素")
        parts.append(
            f"上方约 {info.get('viewports_above', 0)} 屏、下方约 {info.get('viewports_below', 0)} 屏"
        )
        if info.get("scrollable"):
            parts.append("可滚动探索（scroll 动作）")
        page_hint = "\n\n页面概览：" + "；".join(parts) + "。"

    # 确定性校验进上下文：代码级辅助兜底——操作方向与 finish 自查依据
    assertions_text = ""
    if assertions:
        lines = []
        for a in assertions:
            if a.kind == "url_contains":
                lines.append(f"URL 包含 '{a.target}'")
            elif a.kind == "text_visible":
                lines.append(f"页面可见文本 '{a.target}'")
            elif a.kind == "element_visible":
                lines.append(f"元素 role='{a.role}' name='{a.name}' 可见")
        assertions_text = (
            "\n\n确定性校验（辅助兜底，由系统在 finish 后执行，LLM 不可更改）：\n"
            + "\n".join(f"- {x}" for x in lines)
            + "\n你的操作应以满足这些条件为方向；finish 前自查：这些条件当前是否已满足？"
              "若目标已达成但确定性校验未满足，不要 finish——继续操作直到满足，"
              "或 finish + completion_claim=blocked 并说明哪条未满足。"
        )
    try:
        initial_text = (
            f"\n\n初始状态（第一次观察，判断变化以此锚点为准，勿凭记忆）：\n{initial_summary}"
            if initial_summary else ""
        )
        # 缓存友好顺序：固定内容（目标/确定性校验/初始锚点）前置，变化内容
        # （快照/历史/进展/提示）后置——同一 run 内每次决策的 prompt 前缀尽量一致，
        # 最大化 LLM 前缀缓存命中。后续加字段请保持此约束：固定内容不要插到快照之后。
        result = invoke_structured(get_llm(), Action, [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=f"测试目标：{goal}"
                        f"{assertions_text}{initial_text}"
                        f"\n\n当前页面快照：\n"
                        f"{snapshot_view.to_llm_json()}"
                        f"{history_text}{plan_text}{page_hint}{nav_hint}{hint_text}"
            ),
        ])
        if telemetry_sink is not None:
            telemetry_sink(result.telemetry)
        return result.value
    except StructuredOutputError:
        # 交给运行时重新观察并重新决策；不要把单轮格式漂移升级为整条运行错误。
        raise
    except Exception as e:
        raise RuntimeError(f"Agent 模型决策失败：{type(e).__name__}: {e}") from e


# ── 视觉规划与裁决（共用视觉设置，但上下文完全独立）────────
# env：VISION_MODEL / VISION_BASE_URL / VISION_API_KEY（OpenAI 兼容，
# 如硅基流动 Qwen/Qwen2.5-VL-72B-Instruct）；未配置则视觉裁决关闭。
_vision_cache: dict = {}


def vision_enabled() -> bool:
    """视觉裁决是否启用且配置完整。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    from backend.services.settings_service import get_effective_config
    cfg = get_effective_config("vision")
    return bool(cfg.get("enabled") and cfg.get("api_key") and cfg.get("model_name"))


def get_vision_llm():
    """按本地设置创建（并缓存）视觉 LLM 实例（协议同样支持 Anthropic 类接口）。

    Returns:
        已按本地设置创建并缓存的视觉模型客户端。
    """
    from backend.services.settings_service import build_client, get_effective_config
    cfg = get_effective_config("vision")
    model = cfg.get("model_name") or ""
    base_url = cfg.get("base_url") or None
    api_key = cfg.get("api_key") or ""
    protocol = cfg.get("protocol", "openai")
    key = (model, base_url, api_key, protocol)
    if key not in _vision_cache:
        _vision_cache[key] = build_client(
            "vision", protocol=protocol,
            model_name=model, base_url=base_url or "", api_key=api_key,
        )
    return _vision_cache[key]


def clear_caches() -> None:
    """模型设置保存后丢弃旧客户端，下一次调用使用新配置。

    Returns:
        无返回值。
    """
    _llm_cache.clear()
    _vision_cache.clear()




def decide_visual(
    snapshot: PageSnapshot,
    goal: str,
    *,
    images: dict,
    history: list | None = None,
    prev_plan_progress: list | None = None,
    stall_count: int = 0,
    assertions: list | None = None,
    nav_hint: str = "",
    initial_summary: str = "",
    telemetry_sink=None,
) -> Action | None:
    """Choose an action from raw/annotated screenshots plus current geometry.

    Args:
        snapshot: 当前页面的结构化观察快照。
        goal: 测试执行需要完成的目标。
        images: 提供给视觉模型的截图集合。
        history: 此前已经执行的动作历史。
        prev_plan_progress: 上一轮保存的执行计划进度。
        stall_count: 连续未产生有效页面变化的次数。
        assertions: 测试结束后执行的确定性校验。
        nav_hint: 根据最近页面变化生成的导航提示。
        initial_summary: 初始页面的简要观察。
        telemetry_sink: 接收模型调用指标的回调。

    Returns:
        下一步 Agent 动作；无需动作时返回 `None`。
    """
    history_data = [
        {"seq": item.seq, "action": item.action, "status": item.status, "reason": item.reason}
        for item in (history or [])[-5:]
    ]
    text = (
        f"测试目标：{goal}\n当前 observation_id：{snapshot.observation_id}\n"
        f"初始状态：{initial_summary}\n导航提示：{nav_hint}\n停滞次数：{stall_count}\n"
        f"历史：{json.dumps(history_data, ensure_ascii=False)}\n"
        f"上轮计划：{json.dumps([p.model_dump() for p in (prev_plan_progress or [])], ensure_ascii=False)}\n"
        f"确定性校验：{json.dumps([a.model_dump() for a in (assertions or [])], ensure_ascii=False)}\n"
        f"含几何信息的快照：{snapshot.to_visual_json()}"
    )
    content = [
        {"type": "text", "text": text},
        {"type": "text", "text": "原始截图："},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{images['raw']}"}},
        {"type": "text", "text": "带编号标注截图："},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{images['annotated']}"}},
    ]
    try:
        result = invoke_structured(get_vision_llm(), Action, [
            SystemMessage(content=VISUAL_DECISION_PROMPT),
            HumanMessage(content=content),
        ])
        if telemetry_sink is not None:
            telemetry_sink(result.telemetry)
        return result.value
    except StructuredOutputError:
        raise
    except Exception as exc:
        raise RuntimeError(f"视觉模型决策失败：{type(exc).__name__}: {exc}") from exc


def evaluate_semantic(
    *,
    goal: str,
    facts: list,
    assertion_context: str = "",
    plan_progress=None,
    execution_trace: str = "",
    telemetry_sink=None,
) -> SemanticJudgment:
    """Fresh semantic context: goal + deterministic checks + resolved facts + execution record.

    Args:
        goal: 测试执行需要完成的目标。
        facts: 从原始观察中解析出的可核验事实。
        assertion_context: 确定性校验及其执行结果摘要。
        plan_progress: 当前执行计划及其进度。
        execution_trace: 供独立裁决器读取的执行过程摘要。
        telemetry_sink: 接收模型调用指标的回调。

    Returns:
        独立语义裁决结果。
    """
    fact_payload = [item.model_dump(mode="json") if hasattr(item, "model_dump") else item for item in facts]
    trace_text = f"\n\n执行过程（系统运行记录）：\n{execution_trace}" if execution_trace else ""
    result = invoke_structured(get_llm(), SemanticJudgment, [
        SystemMessage(content=SEMANTIC_JUDGE_PROMPT),
        HumanMessage(content=(
            f"测试目标：{goal}\n确定性校验：{assertion_context}\n"
            f"系统解析事实：{json.dumps(fact_payload, ensure_ascii=False)}{trace_text}"
        )),
    ])
    if telemetry_sink is not None:
        telemetry_sink(result.telemetry)
    return result.value


def evaluate_visual(
    *,
    images: list | str,
    goal: str,
    assertion_context: str = "",
    telemetry_sink=None,
) -> VisualJudgment | None:
    """Independent visual judgment that never receives the semantic verdict.

    Args:
        images: 提供给视觉模型的截图集合。
        goal: 测试执行需要完成的目标。
        assertion_context: 确定性校验及其执行结果摘要。
        telemetry_sink: 接收模型调用指标的回调。

    Returns:
        视觉裁决结果；能力不可用时返回 `None`。
    """
    if isinstance(images, str):
        images = [images]
    assertion_text = ""
    if assertion_context:
        assertion_text = (
            f"\n\n确定性断言结果（代码执行）：{assertion_context}\n"
            "若图中状态与断言结果矛盾，以图为准并如实说明。"
        )
    try:
        content: list = [{
            "type": "text",
            "text": f"测试目标：{goal}{assertion_text}\n\n请根据截图独立裁决。",
        }]
        for i, img in enumerate(images):
            label = "第一张（初始状态）：" if i == 0 and len(images) > 1 else "当前截图："
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{img}"}})
        result = invoke_structured(get_vision_llm(), VisualJudgment, [
            SystemMessage(content=VISION_PROMPT),
            HumanMessage(content=content),
        ])
        if telemetry_sink is not None:
            telemetry_sink(result.telemetry)
        return result.value
    except Exception as e:
        raise RuntimeError(f"视觉模型裁决失败：{type(e).__name__}: {e}") from e
