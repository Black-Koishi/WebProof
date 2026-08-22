import unittest

from backend.domain.run_task import aggregate_task_status, can_transition_run


class RunTransitionTest(unittest.TestCase):
    def test_only_legal_execution_transitions_are_accepted(self) -> None:
        self.assertTrue(can_transition_run("queued", "running"))
        self.assertTrue(can_transition_run("running", "review"))
        self.assertTrue(can_transition_run("review", "passed"))
        self.assertFalse(can_transition_run("cancelled", "passed"))
        self.assertFalse(can_transition_run("passed", "failed"))
        self.assertFalse(can_transition_run("unknown", "running"))

    def test_task_status_is_derived_from_all_child_runs(self) -> None:
        self.assertEqual(aggregate_task_status(["passed"]), "passed")
        self.assertEqual(aggregate_task_status(["passed", "failed"]), "partial")
        self.assertEqual(aggregate_task_status(["passed", "review"]), "review")
        self.assertEqual(aggregate_task_status(["error", "failed"]), "partial")
        self.assertEqual(aggregate_task_status(["running", "passed"]), "running")
        self.assertEqual(aggregate_task_status(["passed"], cancelled=True), "cancelled")


if __name__ == "__main__":
    unittest.main()
