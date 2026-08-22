"""Single decision seam with interchangeable DOM and visual adapters."""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Optional, Protocol

from backend.domain.contracts import Action, EvidenceRef, PageSnapshot
from backend.domain.state import AgentState
from backend.reasoning.capabilities import CapabilityRouter
from backend.reasoning.model_calls import is_transient_model_error


@dataclass(frozen=True)
class DecisionContext:
    snapshot: PageSnapshot
    goal: str
    state: AgentState


class DecisionAdapter(Protocol):
    """DOM 与视觉决策器共同遵守的最小接口。"""

    def decide(self, context: DecisionContext) -> Optional[Action]:
        """根据同一决策上下文生成下一动作。

        Args:
            context: 包含页面快照、目标和状态的决策上下文。

        Returns:
            下一步 Agent 动作；无需动作时返回 `None`。
        """
        ...


# ── 共享上下文与指标 ────────────────────────────────

def _record_telemetry(state: AgentState, telemetry) -> None:
    """把一次模型调用指标累计到当前运行状态。

    Args:
        state: 当前测试执行的 Agent 状态。
        telemetry: 一次模型调用返回的指标。

    Returns:
        无返回值。
    """
    state.input_tokens += int(getattr(telemetry, "input_tokens", 0) or 0)
    state.output_tokens += int(getattr(telemetry, "output_tokens", 0) or 0)
    state.model_latency_ms += int(getattr(telemetry, "latency_ms", 0) or 0)


def _planner_context(context: DecisionContext) -> dict:
    """组装 DOM 与视觉规划器共享的历史、计划和导航提示。

    Args:
        context: 包含页面快照、目标和状态的决策上下文。

    Returns:
        处理得到的结构化数据。
    """
    state = context.state
    nav_hint = ""
    if state.action_history and state.page_snapshot:
        last_url = state.action_history[-1].url
        current_url = state.page_snapshot.url
        if last_url and last_url != current_url:
            nav_hint = f"页面已跳转：{last_url} → {current_url}。"
    return {
        "history": state.action_history,
        "prev_plan_progress": state.plan_progress,
        "stall_count": state.stall_count,
        "assertions": state.assertions,
        "nav_hint": nav_hint,
        "initial_summary": state.initial_summary,
        "telemetry_sink": lambda item: _record_telemetry(state, item),
    }


class DOMDecisionAdapter:
    """使用结构化 DOM 快照调用普通规划器。"""

    def __init__(self, planner):
        """绑定 DOM 规划函数。

        Args:
            planner: 底层 DOM 或视觉规划函数。
        """
        self.planner = planner

    def decide(self, context: DecisionContext) -> Optional[Action]:
        """生成 DOM 动作，并在调用方未上报时补记延迟。

        Args:
            context: 包含页面快照、目标和状态的决策上下文。

        Returns:
            下一步 Agent 动作；无需动作时返回 `None`。
        """
        before = context.state.model_latency_ms
        started = time.monotonic()
        try:
            return self.planner(
                context.snapshot,
                context.goal,
                **_planner_context(context),
            )
        finally:
            if context.state.model_latency_ms == before:
                context.state.model_latency_ms += round((time.monotonic() - started) * 1000)


class VisualDecisionAdapter:
    """向视觉规划器提供原始截图、标注截图和 DOM 几何。"""

    def __init__(self, planner, browser_adapter):
        """绑定视觉规划器与截图来源。

        Args:
            planner: 底层 DOM 或视觉规划函数。
            browser_adapter: 提供页面操作和截图的浏览器适配器。
        """
        self.planner = planner
        self.browser_adapter = browser_adapter

    def decide(self, context: DecisionContext) -> Optional[Action]:
        """生成视觉动作，并在调用方未上报时补记延迟。

        Args:
            context: 包含页面快照、目标和状态的决策上下文。

        Returns:
            下一步 Agent 动作；无需动作时返回 `None`。
        """
        images = {
            "raw": self.browser_adapter.screenshot_base64(),
            "annotated": self.browser_adapter.annotated_screenshot_base64(),
        }
        before = context.state.model_latency_ms
        started = time.monotonic()
        try:
            return self.planner(
                context.snapshot,
                context.goal,
                images=images,
                **_planner_context(context),
            )
        finally:
            if context.state.model_latency_ms == before:
                context.state.model_latency_ms += round((time.monotonic() - started) * 1000)


class HybridDecisionAdapter:
    """Route through one seam and account for per-mode model budgets."""

    def __init__(
        self,
        *,
        dom: DecisionAdapter,
        visual: Optional[DecisionAdapter],
        router: Optional[CapabilityRouter] = None,
        visual_budget: int = 6,
        total_budget: int = 30,
    ):
        """装配能力路由、两种 Adapter 及各自调用预算。

        Args:
            dom: DOM 决策适配器。
            visual: 视觉决策适配器或视觉判断结果。
            router: 用于选择 DOM 或视觉模式的能力路由器。
            visual_budget: 单次执行允许的视觉模型调用数。
            total_budget: 单次执行允许的总模型调用数。
        """
        self.dom = dom
        self.visual = visual
        self.router = router or CapabilityRouter()
        self.visual_budget = visual_budget
        self.total_budget = total_budget

    def __call__(self, snapshot: PageSnapshot, goal: str, state: AgentState) -> Optional[Action]:
        """兼容 QARuntime 使用的可调用决策函数接口。

        Args:
            snapshot: 当前页面的结构化观察快照。
            goal: 测试执行需要完成的目标。
            state: 当前测试执行的 Agent 状态。

        Returns:
            下一步 Agent 动作；无需动作时返回 `None`。
        """
        return self.decide(snapshot, goal, state)

    def decide(self, snapshot: PageSnapshot, goal: str, state: AgentState) -> Optional[Action]:
        """按能力和预算选择决策模式，并处理可恢复模型故障。

        Args:
            snapshot: 当前页面的结构化观察快照。
            goal: 测试执行需要完成的目标。
            state: 当前测试执行的 Agent 状态。

        Returns:
            下一步 Agent 动作；无需动作时返回 `None`。
        """
        route = self.router.route(
            goal=goal,
            snapshot=snapshot,
            stall_count=state.stall_count,
            consecutive_failures=state.consecutive_failures,
        )
        state.decision_mode = route.mode
        state.spatial_required = state.spatial_required or route.spatial
        context = DecisionContext(snapshot=snapshot, goal=goal, state=state)
        if route.mode == "dom":
            return self._decide_dom(context)
        if self.visual is None:
            # 视觉能力是增强项。未配置时继续使用同一 DOM 决策链，最终是否需要
            # 复核仍由可核验事实、语义置信度和执行记录决定。
            state.decision_mode = "dom"
            return self._decide_dom(context)
        if state.llm_calls >= self.total_budget - 2:  # reserve semantic + visual judges
            return self._uncertain(snapshot, f"模型调用达到上限 {self.total_budget}")
        if state.visual_calls >= self.visual_budget:
            state.visual_budget_exhausted = True
            # 视觉预算耗尽不自动 uncertain：回退 DOM 模式继续决策，
            # 避免把「工具调用达到上限」误判为「页面证据不足」——
            # 只要 DOM 证据充分，仍应基于页面继续操作或给出完成声明。
            state.decision_mode = "dom"
            return self._decide_dom(context)
        state.visual_calls += 1
        state.llm_calls += 1
        try:
            return self.visual.decide(context)
        except Exception as exc:
            if not is_transient_model_error(exc):
                raise
            return self._model_unavailable(state, snapshot, "视觉")

    def _decide_dom(self, context: DecisionContext) -> Optional[Action]:
        """统一执行普通 DOM 决策以及视觉不可用时的降级决策。

        Args:
            context: 包含页面快照、目标和状态的决策上下文。

        Returns:
            下一步 Agent 动作；无需动作时返回 `None`。
        """
        state = context.state
        if state.llm_calls >= self.total_budget - 1:  # reserve independent semantic judge
            return self._uncertain(context.snapshot, f"模型调用达到上限 {self.total_budget}")
        state.dom_calls += 1
        state.llm_calls += 1
        try:
            return self.dom.decide(context)
        except Exception as exc:
            if not is_transient_model_error(exc):
                raise
            return self._model_unavailable(state, context.snapshot, "Agent")

    @classmethod
    def _model_unavailable(
        cls, state: AgentState, snapshot: PageSnapshot, model_label: str,
    ) -> Action:
        """将瞬态模型故障转换为带现场证据的待复核声明。

        Args:
            state: 当前测试执行的 Agent 状态。
            snapshot: 当前页面的结构化观察快照。
            model_label: 用于错误信息的模型名称。

        Returns:
            下一步 Agent 动作。
        """
        state.decision_model_failures += 1
        state.decision_model_error = (
            f"{model_label}模型请求超时或服务暂时不可用，"
            "系统已停止继续操作并保留现场，等待人工复核。"
        )
        return cls._uncertain(snapshot, state.decision_model_error)

    @staticmethod
    def _uncertain(snapshot: PageSnapshot, reason: str) -> Action:
        """生成无法继续自动执行时的保守结束动作。

        Args:
            snapshot: 当前页面的结构化观察快照。
            reason: 当前状态或判断的原因。

        Returns:
            下一步 Agent 动作。
        """
        if snapshot.body_text.strip():
            quote = snapshot.body_text.strip()[:80]
            evidence = [EvidenceRef(
                observation_id=snapshot.observation_id,
                source_type="body",
                quote=quote,
                claim="视觉能力不可用时的最终页面现场",
            )]
        else:
            evidence = [EvidenceRef(
                observation_id=snapshot.observation_id,
                source_type="url",
                claim="视觉能力不可用时的最终页面地址",
            )]
        return Action(
            action="finish",
            completion_claim="uncertain",
            reason=reason,
            evidence_refs=evidence,
            needs_more_evidence=True,
            evidence_obtainable=False,
        )
