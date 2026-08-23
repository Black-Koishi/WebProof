import unittest
from unittest.mock import patch

from pydantic import ValidationError

from backend.domain.contracts import Action, EvidenceRef, PageElement, PageSnapshot, PlanStep
from backend.domain.state import AgentState, RunStep
from backend.reasoning.capabilities import CapabilityRouter
from backend.reasoning.decision import HybridDecisionAdapter
from backend.reasoning.decision_factory import make_decide
from backend.reasoning.model_calls import StructuredOutputError
from backend.services.runtime import QARuntime, StaleObservationError


def snapshot(**page_info):
    return PageSnapshot(url="http://example.test", title="Example", elements=[], page_info=page_info)


class CapabilityRouterTest(unittest.TestCase):
    def test_spatial_goal_routes_to_visual_mode(self):
        decision = CapabilityRouter().route(
            goal="把蓝色方块拖到右侧目标区域",
            snapshot=snapshot(canvas_count=1),
            stall_count=0,
            consecutive_failures=0,
        )

        self.assertEqual(decision.mode, "visual")
        self.assertEqual(decision.reason, "spatial_goal")

    def test_form_goal_stays_in_dom_mode(self):
        decision = CapabilityRouter().route(
            goal="填写邮箱并提交表单",
            snapshot=PageSnapshot(
                url="http://example.test",
                title="Form",
                elements=[PageElement(index=0, tag="input", accessible_name="邮箱")],
            ),
            stall_count=0,
            consecutive_failures=0,
        )
        self.assertEqual(decision.mode, "dom")

    def test_directional_word_alone_does_not_make_dom_action_visual(self):
        decision = CapabilityRouter().route(
            goal="点击右侧的保存按钮",
            snapshot=PageSnapshot(
                url="http://example.test",
                title="Form",
                elements=[PageElement(index=0, tag="button", accessible_name="保存")],
            ),
            stall_count=0,
            consecutive_failures=0,
        )

        self.assertEqual(decision.mode, "dom")

    def test_two_stalls_or_action_failures_escalate_to_visual(self):
        router = CapabilityRouter()
        snap = snapshot()
        self.assertEqual(
            router.route(goal="完成任务", snapshot=snap, stall_count=2, consecutive_failures=0).reason,
            "repeated_stall",
        )
        self.assertEqual(
            router.route(goal="完成任务", snapshot=snap, stall_count=0, consecutive_failures=2).reason,
            "repeated_action_failure",
        )

    def test_canvas_without_meaningful_dom_target_escalates_to_visual(self):
        decision = CapabilityRouter().route(
            goal="完成页面任务",
            snapshot=snapshot(canvas_count=1),
            stall_count=0,
            consecutive_failures=0,
        )
        self.assertEqual(decision.mode, "visual")
        self.assertEqual(decision.reason, "missing_dom_target")


class CoordinateActionContractTest(unittest.TestCase):
    def test_dom_actions_require_their_structural_fields(self):
        with self.assertRaises(ValidationError):
            Action(action="click")
        with self.assertRaises(ValidationError):
            Action(action="input", element_id=1)
        with self.assertRaises(ValidationError):
            Action(action="drag", element_id=1)
        with self.assertRaises(ValidationError):
            Action(action="navigate")
        with self.assertRaises(ValidationError):
            Action(action="scroll", text="end")

        Action(action="input", element_id=1, text="")
        Action(action="drag", element_id=1, target_element_id=2)
        Action(action="navigate", text="/dashboard")

    def test_click_at_requires_current_observation_and_normalized_coordinates(self):
        action = Action(action="click_at", observation_id=3, x=0.25, y=0.75)
        self.assertEqual(action.observation_id, 3)

        with self.assertRaises(ValidationError):
            Action(action="click_at", x=0.25, y=0.75)
        with self.assertRaises(ValidationError):
            Action(action="click_at", observation_id=3, x=1.1, y=0.5)

    def test_drag_path_has_two_to_twenty_normalized_points(self):
        Action(
            action="drag_path",
            observation_id=2,
            path=[{"x": 0.1, "y": 0.2}, {"x": 0.8, "y": 0.9}],
        )
        with self.assertRaises(ValidationError):
            Action(action="drag_path", observation_id=2, path=[{"x": 0.1, "y": 0.2}])
        with self.assertRaises(ValidationError):
            Action(
                action="drag_path",
                observation_id=2,
                path=[{"x": 0.5, "y": 0.5}] * 21,
            )

    def test_coordinate_action_rejects_stale_observation(self):
        class FakeAdapter:
            def __init__(self):
                self.clicks = []

            def click_at(self, x, y):
                self.clicks.append((x, y))

        adapter = FakeAdapter()
        runtime = QARuntime(adapter, lambda *_: None, vision_evaluator=False)
        state = AgentState(goal="点击目标", page_snapshot=snapshot().model_copy(update={"observation_id": 4}))
        action = Action(action="click_at", observation_id=3, x=0.2, y=0.4)

        with self.assertRaises(StaleObservationError):
            runtime._execute(action, state, RunStep(seq=1, action="click_at", element_id=None))
        self.assertEqual(adapter.clicks, [])

    def test_coordinate_action_uses_normalized_adapter_interface(self):
        class FakeAdapter:
            def __init__(self):
                self.paths = []

            def drag_path(self, points):
                self.paths.append(points)

        adapter = FakeAdapter()
        runtime = QARuntime(adapter, lambda *_: None, vision_evaluator=False)
        state = AgentState(goal="拖动目标", page_snapshot=snapshot().model_copy(update={"observation_id": 4}))
        action = Action(
            action="drag_path",
            observation_id=4,
            path=[{"x": 0.1, "y": 0.2}, {"x": 0.7, "y": 0.8}],
        )

        runtime._execute(action, state, RunStep(seq=1, action="drag_path", element_id=None))
        self.assertEqual(adapter.paths, [[{"x": 0.1, "y": 0.2}, {"x": 0.7, "y": 0.8}]])


class FinishContractTest(unittest.TestCase):
    def test_finish_submits_a_claim_not_a_final_verdict(self):
        action = Action(action="finish", completion_claim="achieved", reason="目标已完成")
        self.assertIsNone(action.verdict)
        self.assertEqual(action.completion_claim, "achieved")

    def test_finish_without_claim_is_rejected_but_legacy_verdict_is_readable(self):
        with self.assertRaises(ValidationError):
            Action(action="finish")
        legacy = Action(action="finish", verdict="PASS")
        self.assertEqual(legacy.verdict, "PASS")

    def test_runtime_merges_persisted_plan_evidence_into_finish(self):
        ref = EvidenceRef(
            observation_id=3,
            source_type="element",
            source_id=4,
            claim="保存成功",
        )
        state = AgentState(
            goal="保存记录",
            page_snapshot=PageSnapshot(
                url="https://example.test/success",
                title="Success",
                elements=[PageElement(index=4, tag="div", text="保存成功")],
                observation_id=3,
            ),
            plan_progress=[PlanStep(
                step="保存记录",
                status="completed",
                evidence="保存成功",
                evidence_refs=[ref],
            )],
        )
        runtime = QARuntime(
            object(),
            lambda *_: Action(action="finish", completion_claim="achieved"),
            vision_evaluator=False,
            semantic_evaluator=lambda **_: None,
        )

        updates = runtime._decide(state)

        self.assertEqual(updates["current_action"].evidence_refs, [ref])
        self.assertEqual(updates["current_action"].plan_progress, state.plan_progress)

    def test_runtime_preserves_prior_steps_and_evidence_between_decisions(self):
        ref = EvidenceRef(
            observation_id=3,
            source_type="element",
            source_id=4,
            claim="保存成功",
        )
        state = AgentState(
            goal="保存后查看详情",
            page_snapshot=PageSnapshot(
                url="https://example.test/success",
                title="Success",
                elements=[PageElement(index=4, tag="div", text="保存成功")],
                observation_id=3,
            ),
            plan_progress=[PlanStep(
                step="保存记录",
                status="completed",
                evidence="保存成功",
                evidence_refs=[ref],
            )],
        )
        next_action = Action(
            action="wait",
            text="100",
            plan_progress=[
                PlanStep(step="保存记录", status="completed", evidence="保存成功"),
                PlanStep(step="查看详情", status="in_progress"),
            ],
        )
        runtime = QARuntime(
            object(),
            lambda *_: next_action,
            vision_evaluator=False,
            semantic_evaluator=lambda **_: None,
        )

        updates = runtime._decide(state)

        self.assertEqual(updates["plan_progress"][0].evidence_refs, [ref])
        self.assertEqual([step.step for step in updates["plan_progress"]], ["保存记录", "查看详情"])


class DecisionSeamTest(unittest.TestCase):
    class StubAdapter:
        def __init__(self, action):
            self.action = action
            self.calls = 0

        def decide(self, _context):
            self.calls += 1
            return self.action

    class FailingAdapter:
        def __init__(self, error):
            self.error = error
            self.calls = 0

        def decide(self, _context):
            self.calls += 1
            try:
                raise self.error
            except Exception as exc:
                raise RuntimeError(f"视觉模型决策失败：{type(exc).__name__}: {exc}") from exc

    def test_hybrid_seam_uses_visual_only_when_router_requests_it(self):
        dom = self.StubAdapter(Action(action="wait", text="100"))
        visual = self.StubAdapter(Action(action="click_at", observation_id=1, x=0.4, y=0.5))
        seam = HybridDecisionAdapter(dom=dom, visual=visual)
        state = AgentState(goal="拖动蓝色方块")
        snap = snapshot(canvas_count=1).model_copy(update={"observation_id": 1})

        action = seam.decide(snap, state.goal, state)

        self.assertEqual(action.action, "click_at")
        self.assertEqual(dom.calls, 0)
        self.assertEqual(visual.calls, 1)
        self.assertEqual(state.visual_calls, 1)
        self.assertTrue(state.spatial_required)

    def test_dom_only_task_never_calls_visual_adapter(self):
        dom = self.StubAdapter(Action(action="wait", text="100"))
        visual = self.StubAdapter(Action(action="wait", text="100"))
        seam = HybridDecisionAdapter(dom=dom, visual=visual)
        state = AgentState(goal="填写登录表单")
        snap = PageSnapshot(
            url="http://example.test",
            title="Form",
            elements=[PageElement(index=0, tag="input", accessible_name="邮箱")],
        )

        seam.decide(snap, state.goal, state)

        self.assertEqual(dom.calls, 1)
        self.assertEqual(visual.calls, 0)
        self.assertEqual(state.dom_calls, 1)

    def test_missing_visual_capability_falls_back_to_dom(self):
        dom = self.StubAdapter(Action(action="wait", text="100"))
        no_visual = HybridDecisionAdapter(dom=dom, visual=None)
        state = AgentState(goal="选择蓝色方块")
        snap = snapshot(canvas_count=1).model_copy(update={"observation_id": 1})
        action = no_visual.decide(snap, state.goal, state)

        self.assertEqual(action.action, "wait")
        self.assertEqual(state.decision_mode, "dom")
        self.assertTrue(state.spatial_required)
        self.assertEqual(dom.calls, 1)

    def test_exhausted_visual_budget_falls_back_to_dom_instead_of_uncertain(self):
        # 视觉预算耗尽不应把「工具调用达到上限」误判为「证据不足」：
        # 回退 DOM 模式继续决策，完成声明由 DOM 证据决定。
        dom = self.StubAdapter(Action(action="wait", text="100"))
        visual = self.StubAdapter(Action(action="wait", text="100"))
        exhausted = HybridDecisionAdapter(dom=dom, visual=visual, visual_budget=6)
        exhausted_state = AgentState(goal="选择蓝色方块", visual_calls=6)
        snap = snapshot(canvas_count=1).model_copy(update={"observation_id": 1})
        stopped = exhausted.decide(snap, exhausted_state.goal, exhausted_state)
        self.assertEqual(stopped.action, "wait")
        self.assertEqual(exhausted_state.decision_mode, "dom")
        self.assertTrue(exhausted_state.visual_budget_exhausted)
        self.assertEqual(visual.calls, 0)
        self.assertEqual(dom.calls, 1)

    def test_invalid_structured_action_reobserves_instead_of_crashing_run(self):
        state = AgentState(goal="点击按钮")
        snap = snapshot().model_copy(update={"observation_id": 1})
        with patch(
            "backend.reasoning.llm.decide",
            side_effect=StructuredOutputError("Action", "坐标格式无效"),
        ), patch("backend.reasoning.llm.vision_enabled", return_value=False):
            decide = make_decide()
            action = decide(snap, state.goal, state)

        self.assertIsNone(action)

    def test_production_decision_factory_never_falls_back_to_demo_rules(self):
        state = AgentState(goal="完成任意真实网站任务")
        snap = snapshot().model_copy(update={"observation_id": 1})
        with patch(
            "backend.reasoning.llm.decide",
            side_effect=RuntimeError("模型认证失败"),
        ), patch("backend.reasoning.llm.vision_enabled", return_value=False):
            decide = make_decide()

            with self.assertRaisesRegex(RuntimeError, "模型认证失败"):
                decide(snap, state.goal, state)

    def test_visual_timeout_stops_uncertain_instead_of_crashing_run(self):
        dom = self.StubAdapter(Action(action="wait", text="100"))
        visual = self.FailingAdapter(TimeoutError("Request timed out"))
        seam = HybridDecisionAdapter(dom=dom, visual=visual)
        state = AgentState(goal="预订最短航班", stall_count=2)
        snap = PageSnapshot(
            url="http://example.test/flights",
            title="Flights",
            body_text="Last reward: -",
            observation_id=12,
            elements=[],
        )

        action = seam.decide(snap, state.goal, state)

        self.assertEqual(action.action, "finish")
        self.assertEqual(action.completion_claim, "uncertain")
        self.assertIn("视觉模型请求超时", action.reason)
        self.assertEqual(state.visual_calls, 1)
        self.assertEqual(state.decision_model_failures, 1)
        self.assertIn("视觉模型请求超时", state.decision_model_error)

    def test_non_transient_visual_error_is_not_hidden(self):
        dom = self.StubAdapter(Action(action="wait", text="100"))
        visual = self.FailingAdapter(ValueError("invalid api key"))
        seam = HybridDecisionAdapter(dom=dom, visual=visual)
        state = AgentState(goal="预订最短航班", stall_count=2)

        with self.assertRaisesRegex(RuntimeError, "invalid api key"):
            seam.decide(snapshot(), state.goal, state)


class StallDetectionTest(unittest.TestCase):
    class StaticLargePageAdapter:
        """静态大页面：滚动只移动视口，DOM/正文不变，但仍有剩余视口可滚。"""

        def __init__(self):
            self.calls = 0

        def observe(self):
            self.calls += 1
            return PageSnapshot(
                url="https://a.test/large",
                title="Large",
                body_text="50.50\nPowered by the internet",
                observation_id=self.calls,
                page_info={"viewports_below": 3, "text_len": 200},
                elements=[PageElement(index=0, tag="td", text="50.50", type="")],
            )

    def test_scroll_exploration_with_remaining_viewport_is_not_a_stall(self):
        runtime = QARuntime(self.StaticLargePageAdapter(), lambda *_: None, vision_evaluator=False)
        state = AgentState(goal="滚动查找目标")
        first = runtime._observe(state)
        self.assertEqual(first["stall_count"], 0)
        state.last_fingerprint = first["last_fingerprint"]
        state.action_history = [RunStep(seq=1, action="scroll", element_id=None, text="down")]

        second = runtime._observe(state)
        self.assertEqual(second["stall_count"], 0)

    def test_same_page_after_non_scroll_action_still_counts_as_stall(self):
        runtime = QARuntime(self.StaticLargePageAdapter(), lambda *_: None, vision_evaluator=False)
        state = AgentState(goal="点击目标")
        first = runtime._observe(state)
        state.last_fingerprint = first["last_fingerprint"]
        state.action_history = [RunStep(seq=1, action="click", element_id=None)]

        second = runtime._observe(state)
        self.assertEqual(second["stall_count"], 1)

    def test_scroll_to_bottom_without_content_left_counts_as_stall(self):
        class BottomAdapter(self.StaticLargePageAdapter):
            def observe(self):
                snap = super().observe()
                return snap.model_copy(update={"page_info": {"viewports_below": 0, "text_len": 200}})

        runtime = QARuntime(BottomAdapter(), lambda *_: None, vision_evaluator=False)
        state = AgentState(goal="滚动查找目标")
        first = runtime._observe(state)
        state.last_fingerprint = first["last_fingerprint"]
        state.action_history = [RunStep(seq=1, action="scroll", element_id=None, text="down")]

        second = runtime._observe(state)
        self.assertEqual(second["stall_count"], 1)
