"""LLM 决策层：PageSnapshot + 目标 → 下一步 Action。

"""
import json
import os

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.contracts import Action, PageSnapshot, SemanticVerdict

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


SYSTEM_PROMPT = """你是 Web 测试 Agent。你的任务是根据「测试目标」「当前页面快照」和「已执行动作历史」，决定下一步唯一的浏览器动作。

动作只能是：navigate / click / input / scroll / wait / finish。
- click / input 必须使用快照里的 element_id（该 id 只对本次快照有效）。
- input 必须给出 text。
- 快照里 input 元素的 text 字段 = 该输入框当前已填写的值（value），placeholder = 提示文字。若输入框已填写（text 非空），不要再重复 input。
- 参考已执行动作历史，不要重复已完成的步骤；按目标推进：填邮箱 → 填密码 → 点击登录。
- 目标达成时输出 finish。
只输出一个 JSON 对象，不要输出任何其他文字：
{"action": "click", "element_id": 3, "text": null, "reason": "简短中文原因"}"""


def decide(snapshot: PageSnapshot, goal: str, history: list | None = None) -> Action | None:
    """LLM 决策下一步 Action；失败返回 None（调用方可回退到规则 stub）。

    history：已执行步骤列表（RunStep），提供上下文避免重复动作。
    """
    history_text = ""
    if history:
        lines = [
            f"{h.seq}. {h.action} id={h.element_id} text={h.text} -> {h.status} | {h.reason}"
            for h in history
        ]
        history_text = "\n\n已执行动作历史：\n" + "\n".join(lines)
    try:
        response = get_llm().invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=f"测试目标：{goal}\n\n当前页面快照：\n"
                        f"{snapshot.model_dump_json(ensure_ascii=False)}"
                        f"{history_text}"
            ),
        ])
        content = response.content.strip()
        # 去掉可能的 markdown 代码块包裹
        if content.startswith("```"):
            content = content.strip("`")
            if content.startswith("json"):
                content = content[4:]
        return Action(**json.loads(content))
    except Exception as e:
        print(f"[llm] 决策失败，回退规则 stub：{e}")
        return None


SEMANTIC_PROMPT = """你是 Web 测试的语义断言评估器。根据「测试目标」和「当前页面快照」，逐条判断语义断言是否成立。

规则：
- PASS：页面证据明确支持该断言成立。
- FAIL：页面证据明确表明该断言不成立。
- REVIEW：证据不足，无法确定——不要猜 PASS/FAIL，输出 REVIEW。
- evidence 必须引用页面中实际出现的文本/DOM 事实，禁止编造。
- 结果与语义断言列表一一对应、顺序一致。

只输出一个 JSON 数组，不要输出任何其他文字：
[{"verdict": "PASS", "confidence": 0.95, "reason": "简短理由", "evidence": ["页面实际文本"]}]"""


def evaluate_semantics(
    snapshot: PageSnapshot,
    goal: str,
    semantic_assertions: list,
) -> list[dict] | None:
    """LLM 语义评估器：逐条裁决语义断言（PASS/FAIL/REVIEW）。

    semantic_assertions: list[Assertion]（kind=semantic）。
    返回 list[SemanticVerdict.dict()]；LLM 不可用/解析失败返回 None（调用方保守 REVIEW）。
    """
    targets = [a.target for a in semantic_assertions]
    try:
        response = get_llm().invoke([
            SystemMessage(content=SEMANTIC_PROMPT),
            HumanMessage(
                content=f"测试目标：{goal}\n\n语义断言列表：\n"
                        f"{json.dumps(targets, ensure_ascii=False)}\n\n当前页面：\n"
                        f"URL: {snapshot.url}\n标题: {snapshot.title}\n"
                        f"页面正文文本：\n{snapshot.body_text or '(无正文文本)'}\n"
                        f"可交互元素：\n{snapshot.model_dump_json(ensure_ascii=False, exclude={'body_text'})}"
            ),
        ])
        data = _parse_json_response(response.content.strip())
        verdicts = [SemanticVerdict(**v) for v in data]
        if len(verdicts) != len(semantic_assertions):
            raise ValueError(f"裁决数量 {len(verdicts)} != 断言数量 {len(semantic_assertions)}")
        return [v.model_dump() for v in verdicts]
    except Exception as e:
        print(f"[llm] 语义评估失败，保守 REVIEW：{e}")
        return None
