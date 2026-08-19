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


class Action(BaseModel):
    action: Literal["navigate", "click", "input", "scroll", "wait", "finish"]
    element_id: Optional[int] = None
    text: Optional[str] = None
    reason: str = ""


class Assertion(BaseModel):
    """确定性断言（最终判定权在断言，不在 Agent 自我感觉）。"""
    kind: Literal["url_contains", "text_visible", "element_visible"]
    target: str = ""
    role: Optional[str] = None
    name: Optional[str] = None
