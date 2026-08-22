"""核心产品语义的本地集成验证。

测试始终使用临时 SQLite，不读取或改写用户的 web_test_agent.db。
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from backend.application import catalog, dashboard as dashboard_app, reviews
from backend.application import run_tasks as run_task_commands
from backend.domain.errors import ModelNotConfiguredError
from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.state import AgentState, RunStep
from backend.persistence.sqlite import database, run_queries
from backend.services import settings_service
from backend.services import run_executor


def _now() -> str:
    """生成测试直接写库时使用的时间字符串。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class ProductIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        database.configure_database(Path(self.temp_dir.name) / "test.db")
        database.initialize()

    def _seed_project(self) -> tuple[dict, dict, dict]:
        project = catalog.create_project("Demo", "https://old.example", "演示项目")
        first = catalog.create_test_case(
            project["id"],
            "登录",
            "/login",
            "完成登录并进入工作台",
            [{"kind": "url_contains", "target": "/dashboard"}],
            max_steps=20,
            timeout=90,
        )
        second = catalog.create_test_case(
            project["id"],
            "搜索",
            "/",
            "搜索并看到结果",
            [{"kind": "element_visible", "target": ".result-list"}],
            max_steps=25,
            timeout=120,
        )
        return project, first, second

    def _configure_agent(self) -> None:
        settings_service.save_setting(
            "agent",
            enabled=True,
            model_name="test-model",
            base_url="https://models.example/v1",
            api_key="secret-1234",
        )

    def test_old_database_migrates_without_losing_rows(self) -> None:
        legacy = Path(self.temp_dir.name) / "legacy.db"
        database.configure_database(legacy)
        with closing(sqlite3.connect(legacy)) as conn:
            conn.executescript(
                """
                CREATE TABLE projects (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    base_url TEXT, created_at TEXT
                );
                CREATE TABLE test_cases (
                    id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT,
                    start_url TEXT, goal TEXT, assertions_json TEXT,
                    max_steps INTEGER, timeout INTEGER, created_at TEXT
                );
                CREATE TABLE test_case_revisions (
                    id INTEGER PRIMARY KEY, test_case_id INTEGER, revision INTEGER,
                    name TEXT, start_url TEXT, goal TEXT, assertions_json TEXT,
                    max_steps INTEGER, timeout INTEGER, created_at TEXT
                );
                CREATE TABLE runs (
                    id INTEGER PRIMARY KEY, test_case_id INTEGER, status TEXT,
                    started_at TEXT, finished_at TEXT, duration REAL,
                    metrics_json TEXT, fail_reason TEXT, screenshots_json TEXT,
                    assertions_json TEXT
                );
                CREATE TABLE test_batches (
                    id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT,
                    description TEXT, test_case_ids TEXT, concurrency INTEGER,
                    status TEXT, created_at TEXT, finished_at TEXT
                );
                CREATE TABLE run_steps (
                    id INTEGER PRIMARY KEY, run_id INTEGER, seq INTEGER,
                    action TEXT, element_id INTEGER, text TEXT, url TEXT,
                    status TEXT, reason TEXT, screenshot_path TEXT
                );
                INSERT INTO projects VALUES (1, '旧项目', 'https://old.example', '2025-01-01');
                INSERT INTO test_cases VALUES (
                    1, 1, '旧测试', '/', '旧任务', '[]', 25, 120, '2025-01-01'
                );
                INSERT INTO runs VALUES (
                    1, 1, 'passed', '2025-01-01', '2025-01-01', 1.0,
                    '{}', '', '[]', '[]'
                );
                """
            )
            conn.commit()
        database.initialize()

        project = catalog.get_project(1)
        run = run_queries.get_run(1)
        revisions = catalog.list_test_case_revisions(1)
        self.assertEqual(project["name"], "旧项目")
        self.assertIsNone(project["archived_at"])
        self.assertEqual(run["status"], "passed")
        self.assertEqual(run["phase"], "completed")
        self.assertEqual(run["failure_code"], "")
        self.assertEqual(run["judgment"], {})
        self.assertEqual(run["oracle"], {})
        self.assertEqual(len(revisions), 1)

    def test_task_snapshot_overrides_cancel_and_archive(self) -> None:
        project, first, second = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"],
                "冒烟测试",
                [
                    {"test_case_id": first["id"], "max_steps": 36, "timeout": 180},
                    {"test_case_id": second["id"]},
                ],
                concurrency=2,
            )

        detail = run_queries.get_task(task["ref"])
        snapshots = [child["tc_snapshot"] for child in detail["runs"]]
        self.assertEqual(detail["kind"], "batch")
        self.assertEqual(snapshots[0]["max_steps"], 36)
        self.assertEqual(snapshots[0]["timeout"], 180)
        self.assertEqual(snapshots[0]["base_url"], "https://old.example")

        catalog.update_project(project["id"], "Demo 2", "https://new.example", "")
        catalog.update_test_case(
            first["id"], "新登录", "/new-login", "新任务", [], 10, 30
        )
        frozen = run_queries.get_run(detail["runs"][0]["id"])["tc_snapshot"]
        self.assertEqual(frozen["base_url"], "https://old.example")
        self.assertEqual(frozen["name"], "登录")
        self.assertEqual(frozen["revision"], 1)

        self.assertTrue(run_task_commands.cancel(task["ref"]))
        cancelled = run_queries.get_task(task["ref"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue(all(r["status"] == "cancelled" for r in cancelled["runs"]))

        archived = catalog.archive_test_case(first["id"])
        self.assertIsNotNone(archived["archived_at"])
        self.assertEqual(len(catalog.list_test_cases(project["id"], "archived")), 1)
        restored = catalog.restore_test_case(first["id"])
        self.assertIsNone(restored["archived_at"])

    def test_manual_review_recomputes_task_and_dashboard(self) -> None:
        project, first, _ = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"], "人工复核", [{"test_case_id": first["id"]}], 1
            )
        run_id = task["primary_run_id"]

        database.write(lambda conn: conn.execute(
            "UPDATE runs SET status='review',phase='completed',started_at=?,finished_at=? "
            "WHERE id=?",
            (_now(), _now(), run_id),
        ))
        from backend.services.batch_executor import recompute_batch_status
        recompute_batch_status(task["id"])
        reviewed = reviews.review_run(run_id, "passed", "人工确认结果正确")

        self.assertEqual(reviewed["status"], "passed")
        self.assertEqual(reviewed["manual_review"]["original_status"], "review")
        self.assertEqual(reviewed["manual_review"]["note"], "人工确认结果正确")
        self.assertEqual(run_queries.get_task(task["ref"])["status"], "passed")
        dashboard = dashboard_app.get_dashboard("24h")
        self.assertEqual(dashboard["task_count"], 1)
        self.assertEqual(dashboard["results"]["passed"], 1)
        self.assertEqual(dashboard["results"]["pass_rate"], 100.0)

    def test_error_is_a_separate_result_and_reduces_pass_rate(self) -> None:
        project, first, second = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"],
                "错误统计",
                [{"test_case_id": first["id"]}, {"test_case_id": second["id"]}],
                1,
            )
        detail = run_queries.get_task(task["ref"])
        passed_id, error_id = [item["id"] for item in detail["runs"]]
        now = _now()
        database.write(lambda conn: conn.executemany(
            "UPDATE runs SET status=?,phase='completed',started_at=?,finished_at=? WHERE id=?",
            [
                ("passed", now, now, passed_id),
                ("error", now, now, error_id),
            ],
        ))

        dashboard = dashboard_app.get_dashboard("24h")
        self.assertEqual(dashboard["results"]["passed"], 1)
        self.assertEqual(dashboard["results"]["failed"], 0)
        self.assertEqual(dashboard["results"]["review"], 0)
        self.assertEqual(dashboard["results"]["error"], 1)
        self.assertEqual(dashboard["completed_test_count"], 2)
        self.assertEqual(dashboard["results"]["pass_rate"], 50.0)

        summary = catalog.list_projects()[0]
        self.assertEqual(summary["passed_count"], 1)
        self.assertEqual(summary["failed_count"], 0)
        self.assertEqual(summary["error_count"], 1)

        overview = catalog.get_project_overview(project["id"])
        self.assertEqual(overview["runs_passed"], 1)
        self.assertEqual(overview["runs_failed"], 0)
        self.assertEqual(overview["runs_error"], 1)

    def test_missing_model_creates_no_task_and_key_is_masked(self) -> None:
        project, first, _ = self._seed_project()
        before = len(run_queries.list_tasks())
        with patch("backend.services.settings_service.is_agent_configured", return_value=False):
            with self.assertRaises(ModelNotConfiguredError):
                run_task_commands.submit(
                    project["id"], "不应创建", [{"test_case_id": first["id"]}], 1
                )
        self.assertEqual(len(run_queries.list_tasks()), before)

        self._configure_agent()
        public = settings_service.list_public_settings()["agent"]
        serialized = json.dumps(public, ensure_ascii=False)
        self.assertTrue(public["api_key_configured"])
        self.assertEqual(public["api_key_hint"], "••••1234")
        self.assertNotIn("secret-1234", serialized)

    def test_run_task_list_supports_server_pagination_and_filters(self) -> None:
        project, first, _ = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            tasks = [
                run_task_commands.submit(
                    project["id"], f"分页任务 {index}", [{"test_case_id": first["id"]}], 1
                )
                for index in range(5)
            ]
        database.write(lambda conn: conn.executemany(
            "UPDATE test_batches SET status=? WHERE id=?",
            [
                ("passed", tasks[0]["id"]),
                ("failed", tasks[1]["id"]),
                ("review", tasks[2]["id"]),
                ("running", tasks[3]["id"]),
                ("running", tasks[4]["id"]),
            ],
        ))

        second_page = run_queries.list_tasks_page(page=2, page_size=2)
        self.assertEqual(second_page["total"], 5)
        self.assertEqual(second_page["page"], 2)
        self.assertEqual(len(second_page["items"]), 2)
        self.assertEqual(second_page["summary"]["running"], 2)
        self.assertEqual(second_page["summary"]["attention"], 2)

        attention = run_queries.list_tasks_page(status="attention", q="分页任务", page=1, page_size=20)
        self.assertEqual(attention["total"], 2)
        self.assertEqual({item["status"] for item in attention["items"]}, {"failed", "review"})

        completed = run_queries.list_tasks_page(status="completed", page=1, page_size=20)
        self.assertEqual(completed["total"], 3)

    def test_run_history_supports_server_pagination(self) -> None:
        project, first, _ = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            tasks = [
                run_task_commands.submit(
                    project["id"], f"历史运行 {index}", [{"test_case_id": first["id"]}], 1
                )
                for index in range(5)
            ]

        second_page = run_queries.list_runs_page(
            test_case_id=first["id"], page=2, page_size=2
        )
        self.assertEqual(second_page["total"], 5)
        self.assertEqual(second_page["page"], 2)
        self.assertEqual(len(second_page["items"]), 2)
        self.assertEqual(second_page["latest"]["id"], tasks[-1]["primary_run_id"])
        self.assertGreater(
            second_page["latest"]["id"], second_page["items"][0]["id"]
        )

    def test_run_task_detail_supports_child_pagination_and_status_filter(self) -> None:
        project, first, second = self._seed_project()
        third = catalog.create_test_case(
            project["id"], "第三个测试", "/third", "完成第三项", [], 12, 60
        )
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"], "分页批量", [
                    {"test_case_id": first["id"]},
                    {"test_case_id": second["id"]},
                    {"test_case_id": third["id"]},
                ], 1
            )
        run_ids = task["run_ids"]
        database.write(lambda conn: conn.executemany(
            "UPDATE runs SET status=?,finished_at=? WHERE id=?",
            [
                ("passed", _now(), run_ids[0]),
                ("failed", _now(), run_ids[1]),
                ("failed", _now(), run_ids[2]),
            ],
        ))

        first_page = run_queries.get_task_page(task["ref"], page=1, page_size=2)
        self.assertEqual(first_page["runs_total"], 3)
        self.assertEqual(first_page["runs_pages"], 2)
        self.assertEqual(len(first_page["runs"]), 2)

        failed = run_queries.get_task_page(
            task["ref"], page=1, page_size=1, status="failed"
        )
        self.assertEqual(failed["runs_total"], 2)
        self.assertEqual(failed["runs_pages"], 2)
        self.assertEqual(failed["runs"][0]["status"], "failed")

    def test_http_api_and_spa_deep_link(self) -> None:
        from fastapi.testclient import TestClient
        from backend.api.app import app

        with TestClient(app) as client:
            created = client.post("/api/projects", json={
                "name": "接口项目",
                "description": "",
                "base_url": "https://api.example",
            })
            self.assertEqual(created.status_code, 201)
            project_id = created.json()["id"]
            case = client.post("/api/test-cases", json={
                "project_id": project_id,
                "name": "接口测试",
                "start_url": "/",
                "goal": "看到首页",
                "assertions": [{"kind": "text_visible", "target": "欢迎"}],
                "max_steps": 12,
                "timeout": 60,
            })
            self.assertEqual(case.status_code, 201)
            overview = client.get(f"/api/projects/{project_id}")
            self.assertEqual(overview.status_code, 200)
            self.assertEqual(overview.json()["test_cases"][0]["name"], "接口测试")

            with patch(
                "backend.services.settings_service.is_agent_configured", return_value=False
            ):
                blocked = client.post("/api/run-tasks", json={
                    "project_id": project_id,
                    "name": "阻塞运行",
                    "test_cases": [{"test_case_id": case.json()["id"]}],
                    "concurrency": 1,
                })
            # 临时库没有 Agent 设置；接口返回可恢复的结构化阻塞，而不创建运行。
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(blocked.json()["detail"]["code"], "MODEL_NOT_CONFIGURED")
            self.assertEqual(client.get("/api/run-tasks").json(), [])
            paged = client.get("/api/run-tasks?page=1&page_size=20")
            self.assertEqual(paged.status_code, 200)
            self.assertEqual(paged.json()["items"], [])
            self.assertEqual(paged.json()["total"], 0)
            self.assertEqual(paged.json()["summary"]["total"], 0)
            run_page = client.get(
                f"/api/runs?test_case_id={case.json()['id']}&page=1&page_size=10"
            )
            self.assertEqual(run_page.status_code, 200)
            self.assertEqual(run_page.json()["items"], [])
            self.assertEqual(run_page.json()["total"], 0)
            self.assertIsNone(run_page.json()["latest"])

            deep_link = client.get(f"/projects/{project_id}")
            self.assertEqual(deep_link.status_code, 200)
            self.assertIn("text/html", deep_link.headers["content-type"])

    def test_scheduler_cancel_keeps_running_and_queued_out_of_failures(self) -> None:
        project, first, second = self._seed_project()
        self._configure_agent()

        def fake_execute(run_id, _tc, cancel_event=None):
            database.write(lambda conn: conn.execute(
                "UPDATE runs SET status='running',phase='observing',started_at=? WHERE id=?",
                (_now(), run_id),
            ))
            cancel_event.wait(2)
            database.write(lambda conn: conn.execute(
                "UPDATE runs SET status='cancelled',phase='completed',finished_at=? WHERE id=?",
                (_now(), run_id),
            ))

        with patch("backend.services.run_executor.execute_run", side_effect=fake_execute):
            task = run_task_commands.submit(
                project["id"],
                "取消测试",
                [{"test_case_id": first["id"]}, {"test_case_id": second["id"]}],
                concurrency=1,
            )
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                states = [r["status"] for r in run_queries.get_task(task["ref"])["runs"]]
                if "running" in states:
                    break
                time.sleep(0.01)
            self.assertIn("running", states)
            self.assertTrue(run_task_commands.cancel(task["ref"]))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                detail = run_queries.get_task(task["ref"])
                if all(r["status"] == "cancelled" for r in detail["runs"]):
                    break
                time.sleep(0.01)

        self.assertEqual(detail["status"], "cancelled")
        self.assertEqual(detail["result_counts"]["cancelled"], 2)
        self.assertEqual(detail["result_counts"]["failed"], 0)
        self.assertEqual(dashboard_app.get_dashboard("24h")["completed_test_count"], 0)

    def test_cancelled_run_cannot_be_overwritten_by_late_worker_result(self) -> None:
        project, first, _ = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"], "取消竞态", [{"test_case_id": first["id"]}], 1
            )
        run_id = task["primary_run_id"]
        self.assertTrue(run_task_commands.cancel(task["ref"]))

        class FakeAdapter:
            def __init__(self, **_kwargs):
                pass

            def screenshot(self, path):
                return path

            def get_benchmark_oracle(self):
                return {}

            def close(self):
                pass

        state = AgentState(goal=first["goal"])
        state.test_status = "passed"

        class FakeRuntime:
            def __init__(self, **_kwargs):
                pass

            def run(self, **_kwargs):
                return state

        with patch.object(run_executor, "BrowserAdapter", FakeAdapter), patch.object(
            run_executor, "QARuntime", FakeRuntime
        ):
            run_executor.execute_run(run_id, first)

        self.assertEqual(run_queries.get_run(run_id)["status"], "cancelled")

    def test_review_and_task_aggregation_rollback_together(self) -> None:
        project, first, _ = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"], "复核事务", [{"test_case_id": first["id"]}], 1
            )
        run_id = task["primary_run_id"]
        database.write(lambda conn: conn.execute(
            "UPDATE runs SET status='review',phase='completed' WHERE id=?", (run_id,)
        ))
        from backend.services.batch_executor import recompute_batch_status
        recompute_batch_status(task["id"])
        database.write(lambda conn: conn.execute(
            "CREATE TRIGGER reject_task_status_update BEFORE UPDATE ON test_batches "
            "BEGIN SELECT RAISE(ABORT, 'blocked task update'); END"
        ))

        with self.assertRaises(sqlite3.IntegrityError):
            reviews.review_run(run_id, "passed", "应该整体回滚")

        saved = run_queries.get_run(run_id)
        self.assertEqual(saved["status"], "review")
        self.assertIsNone(saved["manual_review"])

    def test_restart_recovery_and_css_selector_assertion(self) -> None:
        project, first, second = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_task_commands.submit(
                project["id"],
                "重启恢复",
                [{"test_case_id": first["id"]}, {"test_case_id": second["id"]}],
                1,
            )
        first_run = task["run_ids"][0]
        database.write(lambda conn: conn.execute(
            "UPDATE runs SET status='running',phase='acting' WHERE id=?", (first_run,)
        ))
        self.assertEqual(run_task_commands.recover_interrupted(), 1)
        recovered = run_queries.get_task(task["ref"])
        self.assertEqual(recovered["status"], "cancelled")
        self.assertEqual(recovered["runs"][0]["status"], "error")
        self.assertEqual(recovered["runs"][1]["status"], "cancelled")

        seen: list[str] = []

        class Locator:
            @property
            def first(self):
                return self

            def wait_for(self, **_kwargs):
                return None

        class Page:
            def locator(self, selector):
                seen.append(selector)
                return Locator()

        adapter = BrowserAdapter.__new__(BrowserAdapter)
        adapter.page = Page()
        self.assertTrue(adapter.assert_element_visible("main .result-list > li"))
        self.assertEqual(seen, ["main .result-list > li"])

    def test_new_judgment_metrics_and_oracle_are_persisted(self) -> None:
        project, first, _ = self._seed_project()
        snapshot = run_executor.make_tc_snapshot(first)
        run_id = database.write(lambda conn: conn.execute(
            "INSERT INTO runs (test_case_id,status,phase,tc_snapshot_json) VALUES (?,'queued','queued',?)",
            (first["id"], json.dumps(snapshot, ensure_ascii=False)),
        ).lastrowid)

        class FakeAdapter:
            def __init__(self, **_kwargs):
                pass

            def screenshot(self, path):
                return path

            def get_benchmark_oracle(self):
                return {"available": True, "done": True, "reward": 1}

            def close(self):
                pass

        state = AgentState(goal=first["goal"])
        state.test_status = "failed"
        state.fail_reason = "页面没有出现目标结果"
        state.failure_code = "GOAL_NOT_MET"
        state.judgment = {"status": "failed", "reason": state.fail_reason}
        state.steps_taken = 4
        state.llm_calls = 6
        state.dom_calls = 5
        state.visual_calls = 1
        state.input_tokens = 120
        state.output_tokens = 40
        state.model_latency_ms = 900

        class FakeRuntime:
            def __init__(self, **_kwargs):
                pass

            def run(self, **_kwargs):
                return state

        with patch.object(run_executor, "BrowserAdapter", FakeAdapter), patch.object(
            run_executor, "QARuntime", FakeRuntime
        ):
            run_executor.execute_run(run_id, first)

        saved = run_queries.get_run(run_id)
        self.assertEqual(saved["failure_code"], "GOAL_NOT_MET")
        self.assertEqual(saved["judgment"]["reason"], "页面没有出现目标结果")
        self.assertEqual(saved["oracle"]["reward"], 1)
        self.assertEqual(saved["metrics"]["visual_calls"], 1)
        run_executor.make_step_persister(run_id)(
            RunStep(
                seq=1,
                action="click_at",
                element_id=None,
                observation_id=3,
                action_data={"x": 0.25, "y": 0.75},
            ),
            state,
        )
        step = run_queries.get_run(run_id)["steps"][0]
        self.assertEqual(step["observation_id"], 3)
        self.assertEqual(step["action_data"]["x"], 0.25)


if __name__ == "__main__":
    unittest.main()
