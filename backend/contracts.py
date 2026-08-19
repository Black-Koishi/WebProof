"""项目二接口契约（见 docs/project2-final.md §3）：PageSnapshot / Action / Assertion。

契约是接口协议，改动需经过明确决策，防止实现漂移。
"""
from typing import Literal, Optional

from pydantic import BaseModel


class PageElement(BaseModel):
    index: int
    tag: str
    type: str = ""
    role: str = ""
    text: str = ""
    placeholder: str = ""
    visible: bool = True
    enabled: bool = True


class PageSnapshot(BaseModel):
    url: str
    title: str
    elements: list[PageElement]
    body_text: str = ""  # 页面正文全文（语义评估器依据，截断 3000 字符）


class Action(BaseModel):
    action: Literal["navigate", "click", "input", "scroll", "wait", "finish"]
    element_id: Optional[int] = None
    text: Optional[str] = None
    reason: str = ""


class Assertion(BaseModel):
    """确定性断言（最终判定权在断言，不在 Agent 自我感觉）。

    kind=semantic 时：语义断言，由 LLM Evaluator 独立裁决（PASS/FAIL/REVIEW）。
    判定优先级：硬断言失败 → FAIL（LLM 不可推翻）；硬断言全过才看语义。
    """
    kind: Literal["url_contains", "text_visible", "element_visible", "semantic"]
    target: str = ""
    role: Optional[str] = None
    name: Optional[str] = None


class SemanticVerdict(BaseModel):
    """LLM 语义评估器输出（固定结构化结果，不做自由文本猜判）。"""
    verdict: Literal["PASS", "FAIL", "REVIEW"]
    confidence: float = 0.0
    reason: str = ""
    evidence: list[str] = []
