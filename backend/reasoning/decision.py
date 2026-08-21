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
    def decide(self, context: DecisionContext) -> Optional[Action]: ...


def _record_telemetry(state: AgentState, telemetry) -> None:
    state.input_tokens += int(getattr(telemetry, "input_tokens", 0) or 0)
    state.output_tokens += int(getattr(telemetry, "output_tokens", 0) or 0)
    state.model_latency_ms += int(getattr(telemetry, "latency_ms", 0) or 0)


def _planner_context(context: DecisionContext) -> dict:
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
    def __init__(self, planner):
        self.planner = planner

    def decide(self, context: DecisionContext) -> Optional[Action]:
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
    def __init__(self, planner, browser_adapter):
        self.planner = planner
        self.browser_adapter = browser_adapter

    def decide(self, context: DecisionContext) -> Optional[Action]:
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
        self.dom = dom
        self.visual = visual
        self.router = router or CapabilityRouter()
        self.visual_budget = visual_budget
        self.total_budget = total_budget

    def __call__(self, snapshot: PageSnapshot, goal: str, state: AgentState) -> Optional[Action]:
        return self.decide(snapshot, goal, state)

    def decide(self, snapshot: PageSnapshot, goal: str, state: AgentState) -> Optional[Action]:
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
            if state.llm_calls >= self.total_budget - 1:  # reserve independent semantic judge
                return self._uncertain(snapshot, f"模型调用达到上限 {self.total_budget}")
            state.dom_calls += 1
            state.llm_calls += 1
            try:
                return self.dom.decide(context)
            except Exception as exc:
                if not is_transient_model_error(exc):
                    raise
                return self._model_unavailable(state, snapshot, "Agent")
        if self.visual is None:
            return self._uncertain(snapshot, "任务需要视觉能力，但视觉模型未配置")
        if state.llm_calls >= self.total_budget - 2:  # reserve semantic + visual judges
            return self._uncertain(snapshot, f"模型调用达到上限 {self.total_budget}")
        if state.visual_calls >= self.visual_budget:
            state.visual_budget_exhausted = True
            # 视觉预算耗尽不自动 uncertain：回退 DOM 模式继续决策，
            # 避免把「工具调用达到上限」误判为「页面证据不足」——
            # 只要 DOM 证据充分，仍应基于页面继续操作或给出完成声明。
            if state.llm_calls >= self.total_budget - 1:  # reserve independent semantic judge
                return self._uncertain(snapshot, f"模型调用达到上限 {self.total_budget}")
            state.decision_mode = "dom"
            state.dom_calls += 1
            state.llm_calls += 1
            try:
                return self.dom.decide(context)
            except Exception as exc:
                if not is_transient_model_error(exc):
                    raise
                return self._model_unavailable(state, snapshot, "Agent")
        state.visual_calls += 1
        state.llm_calls += 1
        try:
            return self.visual.decide(context)
        except Exception as exc:
            if not is_transient_model_error(exc):
                raise
            return self._model_unavailable(state, snapshot, "视觉")

    @classmethod
    def _model_unavailable(
        cls, state: AgentState, snapshot: PageSnapshot, model_label: str,
    ) -> Action:
        state.decision_model_failures += 1
        state.decision_model_error = (
            f"{model_label}模型请求超时或服务暂时不可用，"
            "系统已停止继续操作并保留现场，等待人工复核。"
        )
        return cls._uncertain(snapshot, state.decision_model_error)

    @staticmethod
    def _uncertain(snapshot: PageSnapshot, reason: str) -> Action:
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
