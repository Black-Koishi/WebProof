"""项目二接口契约（见 docs/project2-final.md §3）：PageSnapshot / Action / Assertion。

契约是接口协议，改动需经过明确决策，防止实现漂移。
"""
from typing import Literal, Optional

from pydantic import BaseModel, model_validator


class PageElement(BaseModel):
    """单个交互元素：index 是本次快照内的位置序号（瞬态，只对本次观察有效）。"""
    index: int
    tag: str
    type: str = ""
    role: str = ""
    text: str = ""
    placeholder: str = ""
    visible: bool = True
    enabled: bool = True
    checked: Optional[bool] = None  # checkbox/radio 的勾选状态
    parent_text: str = ""  # 所属条目（li/tr）文本：区分同类型多个控件归属
    options: list[dict] = []  # select 的选项列表 [{value, text, selected}]
    frame_id: int = 0  # 所属 frame（0=主文档，iframe 内元素为非 0）
    viewport: str = "in"  # 相对视口位置：in / near（±1 视口）/ far

    def to_llm(self) -> dict:
        """精简序列化：只输出 LLM 决策需要的非空字段（省 token，实测省 ~60%）。

        省略：enabled（disabled 元素不会进枚举）、visible/viewport（已按视口裁剪）、
        role（默认等于 tag）、frame_id（0=主文档）以及所有空值字段。
        """
        d = {"index": self.index, "tag": self.tag}
        if self.type:
            d["type"] = self.type
        if self.text:
            d["text"] = self.text
        if self.placeholder:
            d["placeholder"] = self.placeholder
        if self.checked is not None:
            d["checked"] = self.checked
        if self.parent_text:
            d["parent_text"] = self.parent_text
        if self.options:
            d["options"] = self.options
        if self.role and self.role != self.tag:
            d["role"] = self.role
        if self.frame_id:
            d["frame_id"] = self.frame_id
        return d


class PageSnapshot(BaseModel):
    """一次观察的页面快照：元素列表 + 正文 + 弹窗 + 页面概览。"""
    url: str
    title: str
    elements: list[PageElement]
    body_text: str = ""  # 页面正文全文（语义评估器依据，截断 3000 字符）
    dialogs: list[dict] = []  # 自上次观察以来的弹窗 [{type, message}]（alert/confirm…）
    tabs: dict = {}  # 标签页信息 {total, current_index}
    page_info: dict = {}  # 页面概览 {interactive_total, scroll_y, viewports_above/below, scrollable}
    observation_id: int = 0  # 本次观察的 ID（1 起递增；证据引用用它定位事实来源）

    def to_llm_json(self) -> str:
        """精简序列化快照供 LLM 决策：元素走 to_llm 精简，省 token。"""
        import json
        data = {
            "url": self.url,
            "title": self.title,
            "elements": [e.to_llm() for e in self.elements],
            "body_text": self.body_text,
            "dialogs": self.dialogs,
            "tabs": self.tabs,
            "page_info": self.page_info,
            "observation_id": self.observation_id,
        }
        return json.dumps(data, ensure_ascii=False)


class EvidenceRef(BaseModel):
    """结构化证据引用：引用系统真实 Observation 中的原始事实。

    - observation_id：观察 ID（快照字段，永久可追溯；element index 瞬态，
      但配合 observation_id 后引用即锚定「哪一次观察的哪个元素」）
    - source_type：element（source_id=元素 index）/ url / title / body
      （body=该观察的正文与统计事实，如正文长度增长，无需 source_id）
    - claim：LLM 对该事实的语义解释（系统不核验 claim，只核验引用真实性）
    """
    observation_id: int
    source_type: Literal["element", "url", "title", "body"]
    source_id: Optional[int] = None  # element 时 = 该观察内的元素 index
    claim: str = ""


class PlanStep(BaseModel):
    """plan_progress 条目：子目标 + 状态 + 证据。"""
    step: str
    status: Literal["pending", "in_progress", "completed", "failed"]
    evidence: Optional[str] = None


class Replan(BaseModel):
    """仅在明确新证据下出现的计划调整（防止每轮漂移）。"""
    reason: str = ""
    added_steps: list[str] = []


class Action(BaseModel):
    """每轮决策输出：动作 + 贯穿流程的语义状态。

    语义理解不是事后评估：LLM 每轮显式输出 state_summary / plan_progress，
    维护对测试状态的持续认识。finish = 终止浏览器操作，verdict = Agent 对
    语义结果的判断（PASS/FAIL/REVIEW），两者不在一个枚举里。

    Pydantic 约束：
      - action != finish → verdict 必须为 None
      - action == finish → verdict 必须为 PASS/FAIL/REVIEW
    """
    action: Literal["navigate", "click", "input", "press", "hover", "dblclick", "select",
                    "upload", "drag", "right_click", "scroll", "wait", "finish"]
    element_id: Optional[int] = None
    target_element_id: Optional[int] = None  # 仅 drag：拖拽目标元素
    text: Optional[str] = None  # press=按键名；select=选项；upload=文件内容
    reason: str = ""

    # ── 贯穿流程的语义状态（每轮显式输出）──
    state_summary: str = ""                          # 当前页面状态理解
    plan_progress: list[PlanStep] = []               # 子目标进展（completed/in_progress/...）
    replan: Optional[Replan] = None                  # 仅明确新证据时非空
    verdict: Optional[Literal["PASS", "FAIL", "REVIEW"]] = None  # 仅 finish 时非空
    evidence: list[str] = []                         # 自由文本证据（仅展示，不核验）
    evidence_refs: list[EvidenceRef] = []            # 结构化证据引用（系统核验真实性）
    needs_more_evidence: bool = False                # 是否缺乏证据
    evidence_obtainable: bool = True                 # 证据能否通过继续操作获得
    dialog_response: Optional[str] = None  # 点击后预期弹窗的响应：
    # "accept"=点确定 / "dismiss"=点取消 / 其他字符串=prompt 弹窗的输入文本

    @model_validator(mode="after")
    def check_verdict(self):
        """校验：finish 必须带 verdict，非 finish 动作 verdict 必须为 None。"""
        if self.action == "finish":
            if self.verdict not in ("PASS", "FAIL", "REVIEW"):
                raise ValueError("finish 必须带 verdict（PASS/FAIL/REVIEW）")
        elif self.verdict is not None:
            raise ValueError("非 finish 动作 verdict 必须为 null")
        if self.action == "press" and not self.text:
            raise ValueError("press 必须给出 text（按键名）")
        return self


class Assertion(BaseModel):
    """硬断言（成功条件）：可选、可为空；代码执行，在最终结果上拥有
    不可推翻的否决权。语义判断不是配置项——它由 Agent 贯穿流程维护
    （见 Action.verdict / plan_progress），不是用户填写的断言条目。
    """
    kind: Literal["url_contains", "text_visible", "element_visible"]
    target: str = ""
    role: Optional[str] = None
    name: Optional[str] = None
