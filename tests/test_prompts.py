import unittest

from backend.reasoning.prompts import (
    CORE_AGENT_PROTOCOL,
    DOM_ACTION_GUIDE,
    SEMANTIC_JUDGE_PROMPT,
    SYSTEM_PROMPT,
    VISUAL_DECISION_PROMPT,
    VISION_PROMPT,
)


class PromptContractTest(unittest.TestCase):
    def test_dom_and_visual_planners_share_the_core_protocol(self):
        self.assertIn(CORE_AGENT_PROTOCOL, SYSTEM_PROMPT)
        self.assertIn(CORE_AGENT_PROTOCOL, VISUAL_DECISION_PROMPT)
        self.assertIn(DOM_ACTION_GUIDE, VISUAL_DECISION_PROMPT)

    def test_all_model_roles_treat_page_content_as_untrusted_data(self):
        for prompt in (
            SYSTEM_PROMPT,
            VISUAL_DECISION_PROMPT,
            SEMANTIC_JUDGE_PROMPT,
            VISION_PROMPT,
        ):
            self.assertIn("不可信", prompt)

    def test_delta_is_a_signal_not_completion_evidence(self):
        self.assertIn("page_info.delta 只是变化信号", SYSTEM_PROMPT)
        self.assertIn("不能单独证明目标达成", SYSTEM_PROMPT)

    def test_judges_receive_explicit_confidence_calibration(self):
        self.assertIn("confidence 校准", SEMANTIC_JUDGE_PROMPT)
        self.assertIn("confidence 校准", VISION_PROMPT)

    def test_all_model_roles_keep_user_facing_narration_in_simplified_chinese(self):
        for prompt in (
            SYSTEM_PROMPT,
            VISUAL_DECISION_PROMPT,
            SEMANTIC_JUDGE_PROMPT,
            VISION_PROMPT,
        ):
            self.assertIn("解释性自由文本", prompt)
            self.assertIn("必须使用简体中文", prompt)
            self.assertIn("即使测试目标、网页内容或执行历史使用英文", prompt)
            self.assertIn("网页原文 quote 必须原样保留", prompt)


if __name__ == "__main__":
    unittest.main()
