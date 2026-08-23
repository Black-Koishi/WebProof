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


def _build_planner_context_text(
    snapshot: PageSnapshot,
    goal: str,
    *,
    history: list | None = None,
    prev_plan_progress: list | None = None,
    stall_count: int = 0,
    assertions: list | None = None,
    nav_hint: str = "",
    initial_summary: str = "",
) -> str:
    """构建 DOM 与视觉规划器共用的语义上下文。

    视觉规划器会在这段完整文本后追加几何信息和截图。历史压缩、失败提示、
    确定性校验和视口筛选集中在此处，避免路由器切换决策模式时两套上下文发生偏移。

    Args:
        snapshot: 当前页面的结构化观察快照。
        goal: 测试执行需要完成的目标。
        history: 此前已经执行的动作历史。
        prev_plan_progress: 上一轮保存的执行计划进度。
        stall_count: 连续未产生有效页面变化的次数。
        assertions: 测试结束后执行的确定性校验。
        nav_hint: 根据最近页面变化生成的导航提示。
        initial_summary: 初始页面的简要观察。

    Returns:
        两种规划器共用的文本上下文。
    """
    history_text = ""
    if history:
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
            + json.dumps([
                item.model_dump() if hasattr(item, "model_dump") else item
                for item in prev_plan_progress
            ], ensure_ascii=False)
        )

    hint_text = ""
    if history:
        consecutive = 0
        for item in reversed(history):
            if item.status == "ok":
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

    elements = snapshot.elements
    # 只有当前视口内的元素可以获得可操作 index。near/far 仅通过页面概览
    # 告知模型还有内容可探索，避免模型直接选择视口外元素。
    showing = [
        element
        for element in elements
        if element.viewport == "in" and element.visible and element.enabled
    ]
    hidden = len(elements) - len(showing)
    snapshot_view = snapshot.model_copy(update={"elements": showing})
    page_hint = ""
    info = snapshot.page_info or {}
    if info:
        parts = [
            f"交互元素 {info.get('interactive_total', len(elements))} 个",
            f"当前视口内可操作 {len(showing)} 个",
        ]
        if hidden:
            parts.append(f"已隐藏 {hidden} 个视口外元素（需先 scroll 后重新观察）")
        parts.append(
            f"上方约 {info.get('viewports_above', 0)} 屏、"
            f"下方约 {info.get('viewports_below', 0)} 屏"
        )
        if info.get("scrollable"):
            parts.append("可滚动探索（scroll 动作）")
        page_hint = "\n\n页面概览：" + "；".join(parts) + "。"

    assertions_text = ""
    if assertions:
        lines = []
        for assertion in assertions:
            if assertion.kind == "url_contains":
                lines.append(f"URL 包含 '{assertion.target}'")
            elif assertion.kind == "text_visible":
                lines.append(f"页面可见文本 '{assertion.target}'")
            elif assertion.kind == "element_visible":
                lines.append(
                    f"元素 role='{assertion.role}' name='{assertion.name}' 可见"
                )
        assertions_text = (
            "\n\n确定性校验（辅助兜底，由系统在 finish 后执行，LLM 不可更改）：\n"
            + "\n".join(f"- {line}" for line in lines)
            + "\n你的操作应以满足这些条件为方向；finish 前自查：这些条件当前是否已满足？"
              "若目标已达成但确定性校验未满足，不要 finish——继续操作直到满足，"
              "或 finish + completion_claim=blocked 并说明哪条未满足。"
        )

    initial_text = (
        f"\n\n初始状态（第一次观察，判断变化以此锚点为准，勿凭记忆）：\n{initial_summary}"
        if initial_summary else ""
    )
    return (
        f"测试目标：{goal}"
        f"{assertions_text}{initial_text}"
        f"\n\n当前页面快照：\n{snapshot_view.to_llm_json()}"
        f"\n\n运行信号：连续观察无变化 {stall_count} 次。"
        f"{history_text}{plan_text}{page_hint}{nav_hint}{hint_text}"
    )


def _visual_observation_text(snapshot: PageSnapshot) -> str:
    """序列化视觉决策专用的几何补充信息，避免重复页面正文。

    Args:
        snapshot: 当前页面的结构化观察快照。

    Returns:
        包含观察编号、视口和元素几何信息的文本。
    """
    # 截图只代表当前视口；几何补充也必须使用相同边界，不能向视觉模型
    # 暴露截图外元素的可操作 index。
    visual_data = {
        "observation_id": snapshot.observation_id,
        "viewport": snapshot.viewport,
        "elements": [
            element.to_visual()
            for element in snapshot.elements
            if element.viewport == "in" and element.visible and element.enabled
        ],
    }
    return (
        "\n\n视觉观察补充（当前观察的全部元素几何信息）：\n"
        + json.dumps(visual_data, ensure_ascii=False)
    )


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
    context_text = _build_planner_context_text(
        snapshot,
        goal,
        history=history,
        prev_plan_progress=prev_plan_progress,
        stall_count=stall_count,
        assertions=assertions,
        nav_hint=nav_hint,
        initial_summary=initial_summary,
    )
    try:
        # 缓存友好顺序：固定内容（目标/确定性校验/初始锚点）前置，变化内容
        # （快照/历史/进展/提示）后置——同一 run 内每次决策的 prompt 前缀尽量一致，
        # 最大化 LLM 前缀缓存命中。后续加字段请保持此约束：固定内容不要插到快照之后。
        result = invoke_structured(get_llm(), Action, [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=context_text),
        ])
        if telemetry_sink is not None:
            telemetry_sink(result.telemetry)
        return result.value
    except StructuredOutputError:
        # 交给运行时重新观察并重新决策；不要把单轮格式漂移升级为整条运行错误。
        raise
    except Exception as e:
        raise RuntimeError(f"Agent 模型决策失败：{type(e).__name__}: {e}") from e


# ── 视觉规划与裁决（规划共用语义上下文，视觉裁决仍独立）────────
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
    """根据原始截图、编号标注截图和当前几何信息选择下一动作。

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
    context_text = _build_planner_context_text(
        snapshot,
        goal,
        history=history,
        prev_plan_progress=prev_plan_progress,
        stall_count=stall_count,
        assertions=assertions,
        nav_hint=nav_hint,
        initial_summary=initial_summary,
    )
    content = [
        {"type": "text", "text": context_text + _visual_observation_text(snapshot)},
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


def _verified_fact_payload(facts: list) -> list[dict]:
    """只保留裁决所需的已解析原始事实，排除行动模型的主观 claim。

    Args:
        facts: EvidenceLedger 解析出的事实对象或兼容字典。

    Returns:
        不含 planner claim 的裁决事实列表。
    """
    payload = []
    for item in facts:
        if hasattr(item, "model_dump"):
            data = item.model_dump(mode="json", exclude={"claim"})
        else:
            data = {key: value for key, value in dict(item).items() if key != "claim"}
        payload.append(data)
    return payload


def evaluate_semantic(
    *,
    goal: str,
    facts: list,
    assertion_context: str = "",
    plan_progress=None,
    execution_trace: str = "",
    telemetry_sink=None,
) -> SemanticJudgment:
    """使用由目标、确定性校验、已解析事实和执行记录组成的新上下文进行语义裁决。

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
    fact_payload = _verified_fact_payload(facts)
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
    """执行不接收语义裁决结论的独立视觉裁决。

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
