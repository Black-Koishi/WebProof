"""LLM 决策层：PageSnapshot + 目标 → 下一步 Action。

"""
import json
import os

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.domain.contracts import Action, PageSnapshot
from backend.reasoning.prompts import SYSTEM_PROMPT, VISION_PROMPT

load_dotenv()

_llm_cache: dict = {}


def _parse_json_response(content: str) -> dict | list:
    """去掉 markdown 代码块包裹后解析 JSON。"""
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content)


def get_llm():
    """按环境变量创建（并缓存）LLM 实例：LLM_MODEL / LLM_BASE_URL / LLM_API_KEY。

    默认 deepseek-v4-pro：官方 API 已停用 deepseek-chat 旧别名（2026-07）。
    """
    model = os.getenv("LLM_MODEL", "deepseek-v4-pro")
    base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com") or None
    api_key = os.getenv("LLM_API_KEY", "")
    key = (model, base_url, api_key)
    if key not in _llm_cache:
        _llm_cache[key] = ChatOpenAI(
            model=model,
            api_key=api_key or "not-needed",
            base_url=base_url,
            request_timeout=60.0,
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
) -> Action | None:
    """LLM 决策下一步 Action（含语义状态）；失败返回 None（调用方可回退规则 stub）。

    history：已执行步骤列表（RunStep）。prev_plan_progress：上轮子目标进展，
    供 LLM 在其基础上更新而非凭空重写（防止 plan 漂移）。
    stall_count：页面连续观察无变化的次数（停滞检测提示）。
    assertions：硬断言（成功条件）——最终验收标准，LLM 操作方向与 finish 自查依据。
    nav_hint：上次动作后页面 URL 变化的提示（导航已发生的显式信号）。
    initial_summary：初始状态锚点（第一次观察摘要，判断变化以此为准而非记忆）。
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

    # 硬断言（成功条件）进上下文：最终验收标准——操作方向与 finish 自查依据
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
            "\n\n成功条件（硬断言，由系统在 finish 后确定性执行，LLM 不可更改）：\n"
            + "\n".join(f"- {x}" for x in lines)
            + "\n你的操作应以满足这些条件为方向；finish 前自查：这些条件当前是否已满足？"
              "若目标已达成但成功条件未满足，不要 finish——继续操作直到满足，"
              "或 finish + verdict=FAIL 并说明哪条未满足。"
        )
    try:
        initial_text = (
            f"\n\n初始状态（第一次观察，判断变化以此锚点为准，勿凭记忆）：\n{initial_summary}"
            if initial_summary else ""
        )
        # 缓存友好顺序：固定内容（目标/成功条件/初始锚点）前置，变化内容
        # （快照/历史/进展/提示）后置——同一 run 内每次决策的 prompt 前缀尽量一致，
        # 最大化 LLM 前缀缓存命中。后续加字段请保持此约束：固定内容不要插到快照之后。
        response = get_llm().invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=f"测试目标：{goal}"
                        f"{assertions_text}{initial_text}"
                        f"\n\n当前页面快照：\n"
                        f"{snapshot_view.model_dump_json(ensure_ascii=False)}"
                        f"{history_text}{plan_text}{page_hint}{nav_hint}{hint_text}"
            ),
        ])
        return Action(**_parse_json_response(response.content.strip()))
    except Exception as e:
        print(f"[llm] 决策失败，回退规则 stub：{e}")
        return None


# ── 视觉裁决层（finish 时可选启用，独立于文本决策）────────
# env：VISION_MODEL / VISION_BASE_URL / VISION_API_KEY（OpenAI 兼容，
# 如硅基流动 Qwen/Qwen2.5-VL-72B-Instruct）；未配置则视觉裁决关闭。
_vision_cache: dict = {}


def vision_enabled() -> bool:
    """视觉裁决是否启用（已配置 VISION_API_KEY + VISION_MODEL）。"""
    return bool(os.getenv("VISION_API_KEY") and os.getenv("VISION_MODEL"))


def get_vision_llm():
    """按环境变量创建（并缓存）视觉 LLM 实例。"""
    model = os.getenv("VISION_MODEL", "")
    base_url = os.getenv("VISION_BASE_URL", "") or None
    api_key = os.getenv("VISION_API_KEY", "")
    key = (model, base_url, api_key)
    if key not in _vision_cache:
        _vision_cache[key] = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            request_timeout=60.0,
        )
    return _vision_cache[key]




def evaluate_visual(
    images: list | str,
    goal: str,
    text_verdict: str,
    assertion_context: str = "",
) -> dict | None:
    """视觉独立裁决：截图（一张或前后多张）+ 目标 + 文本判断 → PASS/FAIL/REVIEW。

    assertion_context：硬断言结果摘要（确定性验证通道的期望态，图中必须满足）。
    返回 {"verdict", "reason", "evidence"}；失败返回 None（调用方回退文本判断）。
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
            "text": f"测试目标：{goal}\n\n文本 Agent 的判断：{text_verdict}（仅供参考，"
                    f"以你看到的图为准）{assertion_text}\n\n请根据截图独立裁决。",
        }]
        for i, img in enumerate(images):
            label = "第一张（初始状态）：" if i == 0 and len(images) > 1 else "当前截图："
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{img}"}})
        response = get_vision_llm().invoke([
            SystemMessage(content=VISION_PROMPT),
            HumanMessage(content=content),
        ])
        data = _parse_json_response(response.content.strip())
        if data.get("verdict") not in ("PASS", "FAIL", "REVIEW"):
            raise ValueError(f"非法 verdict: {data.get('verdict')}")
        return {
            "verdict": data["verdict"],
            "reason": data.get("reason", ""),
            "evidence": data.get("evidence", []),
        }
    except Exception as e:
        print(f"[llm] 视觉裁决失败，回退文本判断：{e}")
        return None
