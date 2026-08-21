import unittest

from backend.evals.module import EvaluationModule, EvaluationRecord, load_business_suite
from backend.evals.acceptance import EvaluationBaseline, SPATIAL_BASELINE_TASKS, assess


class EvaluationModuleTest(unittest.TestCase):
    def test_report_uses_oracle_and_classifies_wrong_judgments(self):
        records = [
            EvaluationRecord(
                case_id="a",
                suite="miniwob",
                oracle_passed=True,
                agent_status="passed",
                metrics={"actions": 3, "llm_calls": 4, "visual_calls": 0},
                duration=4.0,
            ),
            EvaluationRecord(
                case_id="b",
                suite="miniwob",
                oracle_passed=False,
                agent_status="passed",
                metrics={"actions": 7, "llm_calls": 8, "visual_calls": 2},
                duration=8.0,
            ),
            EvaluationRecord(
                case_id="c",
                suite="business",
                oracle_passed=False,
                agent_status="review",
                failure_code="VISUAL_CAPABILITY_REQUIRED",
                metrics={"actions": 2, "llm_calls": 3, "visual_calls": 0},
                duration=3.0,
            ),
        ]

        report = EvaluationModule().build_report(
            records,
            metadata={"agent": {"model_name": "demo", "api_key": "must-not-leak"}},
        )

        self.assertEqual(report.total, 3)
        self.assertEqual(report.oracle_passed, 1)
        self.assertAlmostEqual(report.success_rate, 1 / 3)
        self.assertEqual(report.failure_categories["错误 PASS"], 1)
        self.assertEqual(report.failure_categories["观察不足"], 1)
        self.assertNotIn("api_key", str(report.metadata))
        self.assertEqual(report.averages["llm_calls"], 5.0)

    def test_business_suite_contains_twelve_required_flow_types(self):
        cases = load_business_suite()
        self.assertEqual(len(cases), 12)
        self.assertEqual(
            {case.category for case in cases},
            {
                "登录", "表单", "购物车", "编辑删除", "弹窗", "动态内容",
                "多标签页", "文件上传", "Canvas", "拖拽", "颜色", "滑块",
            },
        )

    def test_acceptance_table_matches_effect_targets(self):
        spatial = list(SPATIAL_BASELINE_TASKS)
        mini = []
        for index in range(130):
            passed = index < 105
            mini.append(EvaluationRecord(
                case_id=f"m-{index}",
                case_name=spatial[index] if index < len(spatial) else f"task-{index}",
                category="MiniWoB",
                suite="miniwob",
                oracle_passed=passed,
                agent_status="passed" if passed else "failed",
                metrics={"llm_calls": 10, "visual_calls": 1 if index < len(spatial) else 0},
                duration=10,
            ))
        business = [
            EvaluationRecord(
                case_id=case.id,
                case_name=case.name,
                category=case.category,
                suite="business",
                oracle_passed=True,
                agent_status="passed",
                metrics={"llm_calls": 10, "visual_calls": 0},
                duration=10,
            )
            for case in load_business_suite()
        ]
        report = EvaluationModule().build_report(mini + business)
        baseline = EvaluationBaseline(
            passed_case_names={item.case_name for item in mini[:90]},
            average_llm_calls=10,
            average_duration=10,
        )

        result = assess(report, baseline)

        self.assertTrue(result["passed"])
        self.assertTrue(all(result["checks"].values()))


if __name__ == "__main__":
    unittest.main()
