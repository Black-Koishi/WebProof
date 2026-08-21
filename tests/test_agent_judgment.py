import unittest

from backend.domain.contracts import EvidenceRef, PageElement, PageSnapshot, PlanStep
from backend.domain.state import AgentState
from backend.reasoning.evidence import EvidenceLedger
from backend.reasoning.judgment import SemanticJudgment, VerdictEngine, VisualJudgment
from backend.services.evaluation import FinalGateMixin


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

    def test_missing_visual_capability_and_incomplete_plan_go_to_review(self):
        missing = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic(),
            evidence_valid=True,
            spatial_required=True,
            visual_available=False,
        )
        plan_conflict = self.engine.fuse(
            deterministic_passed=True,
            semantic=self.semantic(),
            evidence_valid=True,
            plan_conflict=True,
        )
        self.assertEqual(missing.status, "review")
        self.assertEqual(missing.failure_code, "VISUAL_CAPABILITY_REQUIRED")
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


class IndependentFinalGateTest(unittest.TestCase):
    class Adapter:
        def screenshot_base64(self):
            return "image"

    class Gate(FinalGateMixin):
        pass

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

        gate._final_gate(state)

        self.assertEqual(state.test_status, "review")  # plan and judgment conflict
        self.assertNotIn("agent_verdict", captured)
        self.assertEqual(state.plan_progress[0].status, "in_progress")
        self.assertEqual(state.judgment["semantic"]["reason"], "页面明确显示保存成功")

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

        gate._final_gate(state)

        self.assertEqual(state.test_status, "passed")
        self.assertNotIn("text_verdict", captured)

    def test_semantic_judge_must_reference_resolved_fact_ids(self):
        gate = self.Gate()
        gate.adapter = self.Adapter()
        gate.semantic_evaluator = lambda **_: SemanticJudgment(
            verdict="PASS", confidence=0.95, reason="成功", fact_ids=["invented-fact"]
        )
        gate.vision_evaluator = None
        state = self.state()
        state.plan_progress = [PlanStep(step="保存记录", status="completed", evidence="保存成功")]

        gate._final_gate(state)

        self.assertEqual(state.test_status, "review")
        self.assertEqual(state.failure_code, "INSUFFICIENT_EVIDENCE")


if __name__ == "__main__":
    unittest.main()
