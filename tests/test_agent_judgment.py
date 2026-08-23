import unittest

from backend.domain.contracts import EvidenceRef, PageElement, PageSnapshot, PlanStep
from backend.domain.state import AgentState, RunStep
from backend.reasoning.evidence import EvidenceFact, EvidenceLedger
from backend.reasoning.judgment import SemanticJudgment, VerdictEngine, VisualJudgment
from backend.reasoning.llm import _verified_fact_payload
from backend.services.evaluation import FinalGate, _execution_trace


class EvidenceLedgerTest(unittest.TestCase):
    def setUp(self):
        self.observation = PageSnapshot(
            url="https://example.test/checkout/success",
            title="订单完成",
            body_text="订单已提交，编号 A-1024。感谢购买。",
            observation_id=2,
            elements=[
                PageElement(index=4, tag="input", text="alice@example.com", checked=None),
                PageElement(index=5, tag="input", text="接受条款", checked=True),
            ],
        )

    def test_body_evidence_requires_an_exact_quote(self):
        ledger = EvidenceLedger([self.observation])
        missing_quote = ledger.resolve([
            EvidenceRef(observation_id=2, source_type="body", claim="订单已提交")
        ])
        wrong_quote = ledger.resolve([
            EvidenceRef(
                observation_id=2,
                source_type="body",
                quote="订单提交失败",
                claim="订单已提交",
            )
        ])
        valid = ledger.resolve([
            EvidenceRef(
                observation_id=2,
                source_type="body",
                quote="编号 A-1024",
                claim="订单已提交",
            )
        ])

        self.assertFalse(missing_quote.all_valid)
        self.assertFalse(wrong_quote.all_valid)
        self.assertTrue(valid.all_valid)
        self.assertEqual(valid.facts[0].value, "编号 A-1024")

    def test_element_evidence_resolves_form_state(self):
        resolved = EvidenceLedger([self.observation]).resolve([
            EvidenceRef(observation_id=2, source_type="element", source_id=5, claim="已勾选")
        ])
        self.assertTrue(resolved.all_valid)
        self.assertEqual(resolved.facts[0].state["checked"], True)

    def test_semantic_judge_payload_excludes_unverified_planner_claim(self):
        payload = _verified_fact_payload([
            EvidenceFact(
                fact_id="obs-2-element-5",
                observation_id=2,
                source_type="element",
                value="提交",
                claim="订单已经创建成功",
            )
        ])

        self.assertEqual(payload[0]["value"], "提交")
        self.assertNotIn("claim", payload[0])

    def test_plan_step_persists_structured_evidence_references(self):
        step = PlanStep(
            step="提交订单",
            status="completed",
            evidence="页面出现订单编号",
            evidence_refs=[EvidenceRef(
                observation_id=2,
                source_type="body",
                quote="编号 A-1024",
                claim="订单已提交",
            )],
        )

        self.assertEqual(step.evidence_refs[0].observation_id, 2)
        self.assertEqual(step.evidence_refs[0].quote, "编号 A-1024")


class VerdictEngineTest(unittest.TestCase):
    def setUp(self):
        self.engine = VerdictEngine(confidence_threshold=0.75)

    def semantic(self, verdict="PASS", confidence=0.9):
        return SemanticJudgment(
            verdict=verdict,
            confidence=confidence,
            reason="证据支持目标已经完成" if verdict == "PASS" else "目标没有完成",
            fact_ids=["obs-2-body"],
        )

    def test_deterministic_failure_always_fails(self):
        outcome = self.engine.fuse(
            deterministic_passed=False,
            semantic=self.semantic(),
            evidence_valid=True,
        )
        self.assertEqual(outcome.status, "failed")
        self.assertEqual(outcome.failure_code, "DETERMINISTIC_CHECK_FAILED")

    def test_low_confidence_or_invalid_evidence_goes_to_review(self):
        low = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic(confidence=0.74),
            evidence_valid=True,
        )
        invalid = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic(),
            evidence_valid=False,
        )
        self.assertEqual(low.status, "review")
        self.assertEqual(invalid.status, "review")
        self.assertEqual(invalid.failure_code, "INSUFFICIENT_EVIDENCE")

    def test_spatial_result_requires_independent_visual_agreement(self):
        conflict = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("PASS"),
            evidence_valid=True,
            spatial_required=True,
            visual_available=True,
            visual=VisualJudgment(verdict="FAIL", confidence=0.9, reason="目标仍在原位"),
        )
        matched = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("PASS"),
            evidence_valid=True,
            spatial_required=True,
            visual_available=True,
            visual=VisualJudgment(verdict="PASS", confidence=0.9, reason="目标已移动"),
        )
        self.assertEqual(conflict.status, "review")
        self.assertEqual(matched.status, "passed")

    def test_missing_optional_visual_does_not_override_semantic_result(self):
        missing = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic(),
            evidence_valid=True,
            spatial_required=True,
            visual_available=False,
        )

        self.assertEqual(missing.status, "passed")
        self.assertIsNone(missing.failure_code)

    def test_incomplete_plan_goes_to_review(self):
        plan_conflict = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic(),
            evidence_valid=True,
            plan_conflict=True,
        )

        self.assertEqual(plan_conflict.status, "review")

    def test_confident_semantic_fail_preserves_real_reason(self):
        outcome = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("FAIL"),
            evidence_valid=True,
        )
        self.assertEqual(outcome.status, "failed")
        self.assertEqual(outcome.failure_code, "GOAL_NOT_MET")
        self.assertEqual(outcome.reason, "目标没有完成")

    def test_agreed_action_allows_lower_confidence_to_auto_close(self):
        # 执行过程与独立判断方向一致时（PASS↔完成、FAIL↔受阻），
        # 0.6 置信度即可自动结案，无需人工复核。
        passed = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("PASS", confidence=0.6),
            evidence_valid=True,
            action_agrees=True,
        )
        self.assertEqual(passed.status, "passed")
        failed = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("FAIL", confidence=0.6),
            evidence_valid=True,
            action_agrees=True,
        )
        self.assertEqual(failed.status, "failed")
        self.assertEqual(failed.failure_code, "GOAL_NOT_MET")

    def test_action_disagreement_keeps_full_threshold(self):
        # 执行过程说完成、机器判断失败（或反之）时，仍按 0.75 门槛送复核。
        outcome = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("FAIL", confidence=0.7),
            evidence_valid=True,
            action_agrees=False,
        )
        self.assertEqual(outcome.status, "review")
        self.assertEqual(outcome.failure_code, "INSUFFICIENT_EVIDENCE")
        # 低到 agreed 阈值之下也无法绕过
        too_low = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic("PASS", confidence=0.59),
            evidence_valid=True,
            action_agrees=True,
        )
        self.assertEqual(too_low.status, "review")


class ExecutionTraceTest(unittest.TestCase):
    def test_trace_describes_actions_without_agent_claim(self):
        state = AgentState(goal="查找深层目标")
        state.action_history = [
            RunStep(seq=1, action="scroll", element_id=None, text="down", url="https://a.test/", status="ok", reason="向下滚动查看"),
            RunStep(seq=2, action="scroll", element_id=None, text=None, url="https://a.test/", status="ok", reason="继续定位"),
            RunStep(seq=3, action="finish", element_id=None, text=None, url="https://a.test/", status="ok", reason="目标已找到", completion_claim="achieved"),
        ]
        trace = _execution_trace(state)
        self.assertIn("1. 滚动（down）", trace)
        self.assertIn("2. 滚动", trace)
        self.assertNotIn("继续定位", trace)
        # finish 步只出现动作，不携带 Agent 的完成声明（独立判断不被锚定）
        self.assertIn("3. 结束", trace)
        self.assertNotIn("目标已找到", trace)
        self.assertNotIn("achieved", trace)

    def test_trace_marks_retries_and_condenses_long_runs(self):
        state = AgentState(goal="g")
        state.action_history = [
            RunStep(seq=i, action="click", element_id=None, text=None, url="https://a.test/", status="retried" if i == 3 else "ok")
            for i in range(1, 61)
        ]
        trace = _execution_trace(state)
        self.assertIn("3. 点击 ↻", trace)
        self.assertIn("中间省略", trace)
        self.assertLess(len(trace), 3000)


class IndependentFinalGateTest(unittest.TestCase):
    class Adapter:
        def screenshot_base64(self):
            return "image"

    class Gate(FinalGate):
        """允许各测试独立注入裁决依赖。"""

        def __init__(self):
            """测试中在实例创建后按场景设置 Adapter。"""

    def state(self):
        observation = PageSnapshot(
            url="https://example.test/success",
            title="Success",
            body_text="保存成功，记录编号 42",
            observation_id=1,
            elements=[],
        )
        return AgentState(
            goal="保存记录",
            observations=[observation],
            page_snapshot=observation,
            agent_verdict="FAIL",  # must not anchor the independent judge
            agent_evidence_refs=[{
                "observation_id": 1,
                "source_type": "body",
                "quote": "保存成功",
                "claim": "记录已保存",
            }],
            plan_progress=[PlanStep(step="保存记录", status="in_progress")],
        )

    def test_fresh_semantic_judge_ignores_planner_verdict_and_does_not_rewrite_plan(self):
        captured = {}

        def semantic_judge(**kwargs):
            captured.update(kwargs)
            return SemanticJudgment(
                verdict="PASS",
                confidence=0.92,
                reason="页面明确显示保存成功",
                fact_ids=[kwargs["facts"][0].fact_id],
            )

        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = semantic_judge
        gate.vision_evaluator = None
        state = self.state()

        gate.evaluate(state)

        self.assertEqual(state.test_status, "review")  # plan and judgment conflict
        self.assertNotIn("agent_verdict", captured)
        self.assertEqual(state.plan_progress[0].status, "in_progress")
        self.assertEqual(state.judgment["semantic"]["reason"], "页面明确显示保存成功")
        self.assertEqual(state.judgment["review_reason"]["code"], "INCOMPLETE_STEPS")
        self.assertIn("保存记录", state.judgment["review_reason"]["summary"])
        self.assertIn("机器判断测试已通过", state.fail_reason)

    def test_failed_result_with_completed_check_step_is_not_a_plan_conflict(self):
        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **kwargs: SemanticJudgment(
            verdict="FAIL",
            confidence=0.96,
            reason="页面显示最后得分为 -1，测试目标没有完成",
            fact_ids=[kwargs["facts"][0].fact_id],
        )
        gate.vision_evaluator = None
        state = self.state()
        state.agent_verdict = "FAIL"
        state.completion_claim = "blocked"
        state.plan_progress = [
            PlanStep(step="检查最终得分", status="completed", evidence="最后得分为 -1")
        ]

        gate.evaluate(state)

        self.assertEqual(state.test_status, "failed")
        self.assertEqual(state.failure_code, "GOAL_NOT_MET")
        self.assertEqual(state.fail_reason, "页面显示最后得分为 -1，测试目标没有完成")
        self.assertNotIn("review_reason", state.judgment)

    def test_action_success_claim_conflicting_with_semantic_fail_explains_both_sides(self):
        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **kwargs: SemanticJudgment(
            verdict="FAIL",
            confidence=0.91,
            reason="页面仍显示未保存",
            fact_ids=[kwargs["facts"][0].fact_id],
        )
        gate.vision_evaluator = None
        state = self.state()
        state.agent_verdict = "PASS"
        state.completion_claim = "achieved"
        state.plan_progress = [PlanStep(step="保存记录", status="completed", evidence="点击了保存")]

        gate.evaluate(state)

        self.assertEqual(state.test_status, "review")
        self.assertEqual(state.judgment["review_reason"]["code"], "ACTION_JUDGMENT_CONFLICT")
        self.assertEqual(state.judgment["review_reason"]["machine_verdict"], "FAIL")
        self.assertEqual(state.judgment["review_reason"]["machine_reason"], "页面仍显示未保存")
        self.assertIn("执行过程认为测试目标已经完成", state.fail_reason)
        self.assertIn("机器判断为失败", state.fail_reason)

    def test_visual_judge_does_not_receive_text_judgment(self):
        captured = {}

        def visual_judge(**kwargs):
            captured.update(kwargs)
            return VisualJudgment(verdict="PASS", confidence=0.9, reason="图中位置正确")

        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **kwargs: SemanticJudgment(
            verdict="PASS",
            confidence=0.9,
            reason="状态已改变",
            fact_ids=[kwargs["facts"][0].fact_id],
        )
        gate.vision_evaluator = visual_judge
        state = self.state()
        state.plan_progress = [PlanStep(step="保存记录", status="completed", evidence="保存成功")]
        state.spatial_required = True

        gate.evaluate(state)

        self.assertEqual(state.test_status, "passed")
        self.assertNotIn("text_verdict", captured)

    def test_unconfigured_optional_visual_does_not_force_review(self):
        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **kwargs: SemanticJudgment(
            verdict="PASS",
            confidence=0.9,
            reason="页面明确显示保存成功",
            fact_ids=[kwargs["facts"][0].fact_id],
        )
        gate.vision_evaluator = None
        state = self.state()
        state.completion_claim = "achieved"
        state.plan_progress = [PlanStep(step="保存记录", status="completed", evidence="保存成功")]
        state.spatial_required = True

        gate.evaluate(state)

        self.assertEqual(state.test_status, "passed")
        self.assertEqual(state.failure_code, "")

    def test_semantic_judge_must_reference_resolved_fact_ids(self):
        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **_: SemanticJudgment(
            verdict="PASS", confidence=0.95, reason="成功", fact_ids=["invented-fact"]
        )
        gate.vision_evaluator = None
        state = self.state()
        state.plan_progress = [PlanStep(step="保存记录", status="completed", evidence="保存成功")]

        gate.evaluate(state)

        self.assertEqual(state.test_status, "review")
        self.assertEqual(state.failure_code, "INSUFFICIENT_EVIDENCE")

    def test_recovered_decision_timeout_stays_review_even_if_later_judge_is_confident(self):
        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **kwargs: SemanticJudgment(
            verdict="PASS",
            confidence=0.93,
            reason="页面看起来已经完成",
            fact_ids=[kwargs["facts"][0].fact_id],
        )
        gate.vision_evaluator = None
        state = self.state()
        state.plan_progress = [PlanStep(step="保存记录", status="completed", evidence="保存成功")]
        state.completion_claim = "uncertain"
        state.decision_model_failures = 1
        state.decision_model_error = "视觉模型请求超时，系统已停止继续操作并保留现场，等待人工复核。"

        gate.evaluate(state)

        self.assertEqual(state.test_status, "review")
        self.assertEqual(state.failure_code, "MODEL_ERROR")
        self.assertEqual(state.fail_reason, state.decision_model_error)
        self.assertEqual(state.judgment["decision_model_error"], state.decision_model_error)


if __name__ == "__main__":
    unittest.main()
