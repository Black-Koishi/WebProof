"""运行状态模型（从 runtime.py 抽出）：RunStep + AgentState。

独立成模块：contracts.py 管「浏览器接口契约」（快照/动作/断言），
state.py 管「单次 run 的运行状态」（逐步记录 + LangGraph 状态），
两者都是纯数据模型，与编排逻辑（runtime.py）解耦。
"""
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from backend.domain.contracts import Action, Assertion, PageSnapshot, PlanStep

# 决策函数签名：PageSnapshot + goal + 运行状态 → 下一步 Action（None = 决策失败）
DecideFn = Callable[[PageSnapshot, str, "AgentState"], Optional[Action]]

# 每步回调：实时落库（前端轮询可见），签名 on_step(step, state)
StepCallback = Callable[["RunStep", "AgentState"], None]


@dataclass
class RunStep:
    """逐步记录：一步 Action + 语义状态 + 结果（对应 run_steps 表雏形）。"""
    seq: int
    action: str
    element_id: Optional[int]
    target_element_id: Optional[int] = None  # drag 的目标元素
    observation_id: Optional[int] = None
    action_data: dict = field(default_factory=dict)
    text: Optional[str] = None
    url: str = ""
    status: str = "ok"  # ok / retried / error
    reason: str = ""
    state_summary: str = ""                 # 该步 LLM 对页面状态的理解
    plan_progress: list[PlanStep] = field(default_factory=list)  # 该步子目标进展
    verdict: Optional[str] = None           # 仅 finish 步有（Agent 语义结论）
    completion_claim: Optional[str] = None  # 新 finish 输出：achieved/blocked/uncertain
    dialogs: list[dict] = field(default_factory=list)  # 该步观察到的弹窗（alert 等）
    screenshot_path: str = ""               # 每步截图路径（决策时看到的画面）


@dataclass
class AgentState:
    """运行状态（契约 §3.3 AgentState 的 LangGraph State 映射，MVP 用 dataclass）。"""
    goal: str
    assertions: list[Assertion] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)          # 子目标（从 plan_progress 提炼）
    plan_progress: list[PlanStep] = field(default_factory=list)  # 每轮最新进展
    replans: list[dict] = field(default_factory=list)      # replan 历史（仅明确新证据）
    page_snapshot: Optional[PageSnapshot] = None           # 当前快照
    current_action: Optional[Action] = None                # decide 产物，act 消费
    action_history: list[RunStep] = field(default_factory=list)
    observations: list[PageSnapshot] = field(default_factory=list)
    retry_count: int = 0
    consecutive_failures: int = 0  # 连续失败计数（成功后清零；护栏按单步语义检查）
    last_fingerprint: str = ""     # 页面停滞检测：上轮归一化指纹
    stall_count: int = 0           # 连续观察无变化次数
    initial_summary: str = ""      # 初始状态锚点（第一次观察摘要，供变化判断对比）
    initial_screenshot: str = ""   # 初始截图 base64（视觉裁决的前后对比用）
    llm_calls: int = 0
    dom_calls: int = 0
    visual_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    model_latency_ms: int = 0
    decision_mode: str = "dom"
    decision_model_failures: int = 0
    decision_model_error: str = ""
    spatial_required: bool = False
    visual_budget_exhausted: bool = False
    screenshots: list[str] = field(default_factory=list)
    steps_taken: int = 0
    started_at: float = field(default_factory=time.monotonic)
    test_status: str = "running"  # running / passed / failed / error / review / cancelled
    fail_reason: str = ""
    agent_verdict: Optional[str] = None     # 旧行动模型预判（兼容读取，独立裁决不会使用）
    agent_evidence: list[str] = field(default_factory=list)
    agent_evidence_refs: list = field(default_factory=list)  # 结构化证据引用（EvidenceRef）
    visual_verdict: Optional[dict] = None  # 视觉独立裁决结果 {verdict, reason, evidence}
    assertion_results: list[tuple] = field(default_factory=list)  # (Assertion, bool) 硬断言
    completion_claim: str = ""
    failure_code: str = ""
    navigation_errors: list[dict] = field(default_factory=list)
    judgment: dict = field(default_factory=dict)

    @property
    def elapsed(self) -> float:
        """已运行时长（秒）。

        Returns:
            处理得到的数值。
        """
        return time.monotonic() - self.started_at
