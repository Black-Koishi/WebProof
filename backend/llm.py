"""LLM 决策层：PageSnapshot + 目标 → 下一步 Action。

"""
import json
import os

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.contracts import Action, PageSnapshot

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
    """按环境变量创建（并缓存）LLM 实例：LLM_MODEL / LLM_BASE_URL / LLM_API_KEY。"""
    model = os.getenv("LLM_MODEL", "deepseek-chat")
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


SYSTEM_PROMPT = """你是 Web 测试 Agent。根据「测试目标」「当前页面快照」「已执行动作历史」和「上轮计划进展」，持续判断页面状态并决定下一步动作。

语义理解贯穿整个流程：每轮都必须显式输出你的语义状态，而不是只在最后判断成功与否。

只输出一个 JSON 对象，不要输出任何其他文字：
{"state_summary": "当前页面状态的一句话理解", "plan_progress": [{"step": "登录", "status": "completed", "evidence": "页面右上角显示用户名"}], "replan": null, "action": "click", "element_id": 3, "text": null, "reason": "简短中文原因", "verdict": null, "evidence": [], "needs_more_evidence": false, "evidence_obtainable": true}

规则：
1. 动作只能是 navigate / click / input / scroll / wait / finish。
2. click / input 必须使用快照里的 element_id（该 id 只对本次快照有效）；input 必须给出 text。
3. 快照里 input 的 text 字段 = 当前已填值；已填写的输入框不要重复 input。
4. plan_progress 是「测试目标拆解出的子目标」进展：
   - 子目标列表保持稳定，不要每轮重新拆解或改名；只有当页面出现明确新证据（如结账前必须先填配送地址）时才用 replan 说明并增补子目标。
   - 每轮更新各子目标 status：pending / in_progress / completed / failed；completed 必须附页面证据。
5. 不确定时默认继续探索（观察/滚动/尝试入口），不要急着 finish；只有当「当前环境无法获得所需证据」时（如结果依赖人工审批），才可 finish + verdict=REVIEW。
6. 目标全部达成且页面证据明确 → finish + verdict=PASS + evidence（页面实际文本，禁止编造）。
   页面明确表明目标无法达成（如支付失败）→ finish + verdict=FAIL + evidence。
7. 非 finish 动作 verdict 必须为 null。
8. 参考已执行历史，不要重复已完成的步骤。"""


def decide(
    snapshot: PageSnapshot,
    goal: str,
    history: list | None = None,
    prev_plan_progress: list | None = None,
) -> Action | None:
    """LLM 决策下一步 Action（含语义状态）；失败返回 None（调用方可回退规则 stub）。

    history：已执行步骤列表（RunStep）。prev_plan_progress：上轮子目标进展，
    供 LLM 在其基础上更新而非凭空重写（防止 plan 漂移）。
    """
    history_text = ""
    if history:
        lines = [
            f"{h.seq}. {h.action} id={h.element_id} text={h.text} -> {h.status} | {h.reason}"
            for h in history
        ]
        history_text = "\n\n已执行动作历史：\n" + "\n".join(lines)
    plan_text = ""
    if prev_plan_progress:
        plan_text = (
            "\n\n上轮计划进展：\n"
            + json.dumps([p.model_dump() if hasattr(p, "model_dump") else p
                          for p in prev_plan_progress], ensure_ascii=False)
        )
    try:
        response = get_llm().invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=f"测试目标：{goal}\n\n当前页面快照：\n"
                        f"{snapshot.model_dump_json(ensure_ascii=False)}"
                        f"{history_text}{plan_text}"
            ),
        ])
        return Action(**_parse_json_response(response.content.strip()))
    except Exception as e:
        print(f"[llm] 决策失败，回退规则 stub：{e}")
        return None
