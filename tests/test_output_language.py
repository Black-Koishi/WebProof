import unittest

from pydantic import ValidationError

from backend.domain.contracts import Action, EvidenceRef, PlanStep, Replan
from backend.reasoning.judgment import SemanticJudgment, VisualJudgment


class OutputLanguageContractTest(unittest.TestCase):
    def test_action_rejects_english_only_user_facing_narration(self):
        with self.assertRaises(ValidationError):
            Action(
                action="wait",
                text="100",
                reason="Wait for the page to load.",
                state_summary="The login page is ready.",
            )

        with self.assertRaises(ValidationError):
            Action(
                action="wait",
                text="100",
                plan_progress=[PlanStep(
                    step="Submit the form",
                    status="in_progress",
                )],
            )

    def test_judges_reject_english_only_user_facing_narration(self):
        with self.assertRaises(ValidationError):
            SemanticJudgment(
                verdict="PASS",
                confidence=0.9,
                reason="The observed facts prove the goal was achieved.",
            )

        with self.assertRaises(ValidationError):
            VisualJudgment(
                verdict="PASS",
                confidence=0.9,
                reason="The target is visible in the screenshot.",
                evidence=["The green success message is visible."],
            )

    def test_nested_user_facing_narration_uses_the_same_contract(self):
        invalid_builders = (
            lambda: EvidenceRef(
                observation_id=1,
                source_type="body",
                quote="Order complete",
                claim="The order is complete.",
            ),
            lambda: PlanStep(
                step="提交订单",
                status="completed",
                evidence="The order is complete.",
            ),
            lambda: Replan(
                reason="需要补充一个步骤。",
                added_steps=["Verify the result"],
            ),
            lambda: Action(
                action="wait",
                text="100",
                evidence=["The page shows a success message."],
            ),
            lambda: VisualJudgment(
                verdict="PASS",
                confidence=0.9,
                reason="截图支持目标已经完成。",
                evidence=["The green success message is visible."],
            ),
        )

        for build in invalid_builders:
            with self.subTest(builder=build):
                with self.assertRaises(ValidationError):
                    build()

    def test_chinese_narration_can_preserve_english_page_terms(self):
        action = Action(
            action="input",
            element_id=3,
            text="standard_user",
            reason="在 Username 输入框填写 standard_user。",
            state_summary="Login 页面已经加载。",
            plan_progress=[PlanStep(
                step="提交 Login 表单",
                status="in_progress",
                evidence="页面显示 Login 按钮。",
            )],
            replan=Replan(
                reason="需要先完成 Login。",
                added_steps=["验证 inventory 页面"],
            ),
            evidence=["页面包含 Username 字段。"],
            evidence_refs=[EvidenceRef(
                observation_id=1,
                source_type="body",
                quote="Username",
                claim="页面显示 Username 输入框。",
            )],
        )

        self.assertEqual(action.text, "standard_user")
        self.assertEqual(action.evidence_refs[0].quote, "Username")

    def test_schema_describes_the_language_contract_to_the_model(self):
        action_schema = Action.model_json_schema()
        judgment_schema = SemanticJudgment.model_json_schema()

        self.assertIn("简体中文", action_schema["properties"]["reason"]["description"])
        self.assertIn("简体中文", action_schema["properties"]["state_summary"]["description"])
        self.assertIn(
            "简体中文",
            action_schema["$defs"]["PlanStep"]["properties"]["step"]["description"],
        )
        self.assertIn("简体中文", judgment_schema["properties"]["reason"]["description"])


if __name__ == "__main__":
    unittest.main()
