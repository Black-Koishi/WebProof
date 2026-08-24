"""WebProof 领域接口契约：PageSnapshot / Action / Assertion。

契约是接口协议，改动需经过明确决策，防止实现漂移。
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.domain.output_language import ChineseNarrative


class NormalizedPoint(BaseModel):
    """与当前像素尺寸无关的视口归一化坐标。"""
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class BoundingBox(BaseModel):
    x: float
    y: float
    width: float = Field(ge=0)
    height: float = Field(ge=0)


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
    accessible_name: str = ""
    bbox: Optional[BoundingBox] = None
    styles: dict[str, str] = Field(default_factory=dict)

    def to_llm(self) -> dict:
        """精简序列化：只输出 LLM 决策需要的非空字段（省 token，实测省 ~60%）。

        省略：enabled（disabled 元素不会进枚举）、visible/viewport（已按视口裁剪）、
        role（默认等于 tag）、frame_id（0=主文档）以及所有空值字段。

        Returns:
            处理得到的结构化数据。
        """
        d = {"index": self.index, "tag": self.tag}
        if self.type:
            d["type"] = self.type
        if self.text:
            d["text"] = self.text
        if self.placeholder:
            d["placeholder"] = self.placeholder
        if self.accessible_name and self.accessible_name != self.text:
            d["accessible_name"] = self.accessible_name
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

    def to_visual(self) -> dict:
        """为视觉规划器生成包含几何信息的元素表示，DOM 模式仍使用精简表示。

        Returns:
            处理得到的结构化数据。
        """
        data = self.to_llm()
        if self.bbox is not None:
            data["bbox"] = self.bbox.model_dump()
        if self.styles:
            data["styles"] = self.styles
        return data


class PageSnapshot(BaseModel):
    """一次观察的页面快照：元素列表 + 正文 + 弹窗 + 页面概览。"""
    url: str  # 地址
    title: str  # 标题
    elements: list[PageElement]
    body_text: str = ""  # 页面正文全文（语义评估器依据，截断 3000 字符）
    dialogs: list[dict] = []  # 自上次观察以来的弹窗 [{type, message}]（alert/confirm…）
    tabs: dict = {}  # 标签页信息 {total, current_index}
    page_info: dict = {}  # 页面概览 {interactive_total, scroll_y, viewports_above/below, scrollable}
    observation_id: int = 0  # 本次观察的 ID（1 起递增；证据引用用它定位事实来源）
    viewport: dict = Field(default_factory=dict)
    screenshot_ref: str = ""

    def to_llm_json(self) -> str:
        """精简序列化快照供 LLM 决策：元素走 to_llm 精简，省 token。

        Returns:
            处理得到的文本。
        """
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
            "viewport": self.viewport,
            "screenshot_ref": self.screenshot_ref,
        }
        return json.dumps(data, ensure_ascii=False)

    def to_visual_json(self) -> str:
        """把页面观察序列化为包含几何信息的 JSON，供坐标决策使用。

        Returns:
            处理得到的文本。
        """
        import json
        data = self.model_dump(exclude={"elements"})
        data["elements"] = [element.to_visual() for element in self.elements]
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
    claim: ChineseNarrative = ""
    quote: str = ""  # body 引用必须给出可在原始正文中逐字找到的短片段

    @field_validator("claim", "quote", mode="before")
    @classmethod
    def normalize_optional_text(cls, value):
        """把模型返回的 null 规范化为空字符串。

        Args:
            value: 需要校验、转换或保存的值。

        Returns:
            校验并规范化后的字段值。
        """
        # JSON 模型常把有默认值的字符串写成 null。这里转换为空字符串
        # 不会伪造证据；body 的空 quote 仍会在 EvidenceLedger 中判无效。
        return "" if value is None else value


class PlanStep(BaseModel):
    """plan_progress 条目：子目标 + 状态 + 证据。"""
    step: ChineseNarrative
    status: Literal["pending", "in_progress", "completed", "failed"]
    evidence: Optional[ChineseNarrative] = None
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)

    @field_validator("evidence_refs", mode="before")
    @classmethod
    def normalize_evidence_refs(cls, value):
        """兼容模型将可选证据引用列表输出为 null。

        Args:
            value: 模型返回的证据引用列表或 null。

        Returns:
            可由 Pydantic 继续校验的列表。
        """
        return [] if value is None else value


class Replan(BaseModel):
    """仅在明确新证据下出现的计划调整（防止每轮漂移）。"""
    reason: ChineseNarrative = ""
    added_steps: list[ChineseNarrative] = []


class Action(BaseModel):
    """每轮决策输出：动作 + 贯穿流程的语义状态。

    语义理解不是事后评估：LLM 每轮显式输出 state_summary / plan_progress，
    维护对测试状态的持续认识。finish 只终止浏览器操作并提交完成声明；
    最终 PASS/FAIL/REVIEW 由独立裁决器决定。

    Pydantic 约束：
      - 新输出：finish 必须带 completion_claim
      - 旧记录：仍接受 finish + verdict，但裁决器不会读取它
    """
    action: Literal["navigate", "click", "click_at", "input", "press", "hover", "dblclick", "select",
                    "upload", "drag", "drag_path", "right_click", "scroll", "wait", "finish"]
    element_id: Optional[int] = None
    target_element_id: Optional[int] = None  # 仅 drag：拖拽目标元素
    text: Optional[str] = None  # press=按键名；select=选项；upload=文件内容
    observation_id: Optional[int] = None
    x: Optional[float] = Field(default=None, ge=0, le=1)
    y: Optional[float] = Field(default=None, ge=0, le=1)
    path: list[NormalizedPoint] = Field(default_factory=list)
    reason: ChineseNarrative = ""

    # ── 贯穿流程的语义状态（每轮显式输出）──
    state_summary: ChineseNarrative = ""             # 当前页面状态理解
    plan_progress: list[PlanStep] = []               # 子目标进展（completed/in_progress/...）
    replan: Optional[Replan] = None                  # 仅明确新证据时非空
    verdict: Optional[Literal["PASS", "FAIL", "REVIEW"]] = None  # 仅 finish 时非空
    completion_claim: Optional[Literal["achieved", "blocked", "uncertain"]] = None
    evidence: list[ChineseNarrative] = []             # 自由文本证据（仅展示，不核验）
    evidence_refs: list[EvidenceRef] = []            # 结构化证据引用（系统核验真实性）
    needs_more_evidence: bool = False                # 是否缺乏证据
    evidence_obtainable: bool = True                 # 证据能否通过继续操作获得
    dialog_response: Optional[str] = None  # 点击后预期弹窗的响应：
    # "accept"=点确定 / "dismiss"=点取消 / 其他字符串=prompt 弹窗的输入文本

    @field_validator("evidence", mode="before")
    @classmethod
    def normalize_evidence(cls, value):
        """兼容模型把单条自由文本证据返回为字符串。

        Args:
            value: 需要校验、转换或保存的值。

        Returns:
            校验并规范化后的字段值。
        """
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return value

    @field_validator("evidence_refs", "plan_progress", mode="before")
    @classmethod
    def normalize_optional_lists(cls, value):
        """把模型返回的可选列表 null 规范化为空列表。

        Args:
            value: 需要校验、转换或保存的值。

        Returns:
            校验并规范化后的字段值。
        """
        return [] if value is None else value

    @field_validator("reason", "state_summary", mode="before")
    @classmethod
    def normalize_optional_text(cls, value):
        """把动作说明中的 null 规范化为空字符串。

        Args:
            value: 需要校验、转换或保存的值。

        Returns:
            校验并规范化后的字段值。
        """
        return "" if value is None else value

    @model_validator(mode="before")
    @classmethod
    def normalize_non_finish_metadata(cls, value):
        """清除普通动作上误带的结束声明，保留动作本身。

        Args:
            value: 需要校验、转换或保存的值。

        Returns:
            校验并规范化后的字段值。
        """
        # action 是真正要执行的命令。模型若在普通动作上误带结束声明，
        # 清除声明比终止整条运行安全，也不会改变动作本身的语义。
        if isinstance(value, dict) and value.get("action") not in (None, "finish"):
            value = dict(value)
            value["verdict"] = None
            value["completion_claim"] = None
        return value

    @model_validator(mode="after")
    def check_verdict(self):
        """校验新版完成声明，同时兼容旧行动模型输出的 verdict。

        Returns:
            校验并规范化后的字段值。
        """
        if self.action == "finish":
            if self.completion_claim is None and self.verdict not in ("PASS", "FAIL", "REVIEW"):
                raise ValueError("finish 必须带 completion_claim")
        elif self.verdict is not None or self.completion_claim is not None:
            raise ValueError("非 finish 动作不能带 verdict/completion_claim")
        if self.action == "press" and not self.text:
            raise ValueError("press 必须给出 text（按键名）")
        if self.action == "click_at":
            if self.observation_id is None or self.x is None or self.y is None:
                raise ValueError("click_at 必须携带 observation_id、x 和 y")
        if self.action == "drag_path":
            if self.observation_id is None:
                raise ValueError("drag_path 必须携带 observation_id")
            if not 2 <= len(self.path) <= 20:
                raise ValueError("drag_path 必须包含 2 到 20 个路径点")
        element_actions = {
            "click", "input", "hover", "dblclick", "select", "upload", "right_click",
        }
        if self.action in element_actions and self.element_id is None:
            raise ValueError(f"{self.action} 必须携带 element_id")
        if self.action in {"input", "select", "upload"} and self.text is None:
            raise ValueError(f"{self.action} 必须携带 text")
        if self.action == "drag":
            if self.element_id is None or self.target_element_id is None:
                raise ValueError("drag 必须携带 element_id 和 target_element_id")
        if self.action == "navigate" and not (self.text or "").strip():
            raise ValueError("navigate 必须携带目标 URL（text）")
        if self.action == "scroll" and self.text not in (None, "down", "up", "left", "right"):
            raise ValueError("scroll text 只能是 down/up/left/right")
        if self.action == "wait" and self.text is not None:
            try:
                delay = int(self.text)
            except (TypeError, ValueError) as exc:
                raise ValueError("wait text 必须是非负整数毫秒") from exc
            if delay < 0:
                raise ValueError("wait text 必须是非负整数毫秒")
        return self


class Assertion(BaseModel):
    """确定性校验：可选、可为空；代码执行，在最终结果上拥有
    不可推翻的否决权。语义判断不是配置项，由独立裁决器读取证据事实完成，
    不是用户填写的断言条目。
    """
    kind: Literal["url_contains", "text_visible", "element_visible"]
    target: str = ""
    role: Optional[str] = None
    name: Optional[str] = None
