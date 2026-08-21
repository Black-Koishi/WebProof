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
from pathlib import Path
from unittest.mock import patch

from backend.infra import db
from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.state import AgentState, RunStep
from backend.services import run_service, settings_service
from backend.services import run_executor


class ProductIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        db.init_db()

    def _seed_project(self) -> tuple[dict, dict, dict]:
        project = run_service.create_project("Demo", "https://old.example", "演示项目")
        first = run_service.create_test_case(
            project["id"],
            "登录",
            "/login",
            "完成登录并进入工作台",
            [{"kind": "url_contains", "target": "/dashboard"}],
            max_steps=20,
            timeout=90,
        )
        second = run_service.create_test_case(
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
        db.DB_PATH = legacy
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
        db.init_db()

        project = run_service.get_project(1)
        run = run_service.get_run(1)
        revisions = run_service.list_test_case_revisions(1)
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
            task = run_service.create_run_task(
                project["id"],
                "冒烟测试",
                [
                    {"test_case_id": first["id"], "max_steps": 36, "timeout": 180},
                    {"test_case_id": second["id"]},
                ],
                concurrency=2,
            )

        detail = run_service.get_run_task(task["ref"])
        snapshots = [child["tc_snapshot"] for child in detail["runs"]]
        self.assertEqual(detail["kind"], "batch")
        self.assertEqual(snapshots[0]["max_steps"], 36)
        self.assertEqual(snapshots[0]["timeout"], 180)
        self.assertEqual(snapshots[0]["base_url"], "https://old.example")

        run_service.update_project(project["id"], "Demo 2", "https://new.example", "")
        run_service.update_test_case(
            first["id"], "新登录", "/new-login", "新任务", [], 10, 30
        )
        frozen = run_service.get_run(detail["runs"][0]["id"])["tc_snapshot"]
        self.assertEqual(frozen["base_url"], "https://old.example")
        self.assertEqual(frozen["name"], "登录")
        self.assertEqual(frozen["revision"], 1)

        self.assertTrue(run_service.cancel_task(task["ref"]))
        cancelled = run_service.get_run_task(task["ref"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue(all(r["status"] == "cancelled" for r in cancelled["runs"]))

        archived = run_service.archive_test_case(first["id"])
        self.assertIsNotNone(archived["archived_at"])
        self.assertEqual(len(run_service.list_test_cases(project["id"], "archived")), 1)
        restored = run_service.restore_test_case(first["id"])
        self.assertIsNone(restored["archived_at"])

    def test_manual_review_recomputes_task_and_dashboard(self) -> None:
        project, first, _ = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_service.create_run_task(
                project["id"], "人工复核", [{"test_case_id": first["id"]}], 1
            )
        run_id = task["primary_run_id"]

        db.write(lambda conn: conn.execute(
            "UPDATE runs SET status='review',phase='completed',started_at=?,finished_at=? "
            "WHERE id=?",
            (run_service._now(), run_service._now(), run_id),
        ))
        from backend.services.batch_executor import recompute_batch_status
        recompute_batch_status(task["id"])
        reviewed = run_service.review_run(run_id, "passed", "人工确认结果正确")

        self.assertEqual(reviewed["status"], "passed")
        self.assertEqual(reviewed["manual_review"]["original_status"], "review")
        self.assertEqual(reviewed["manual_review"]["note"], "人工确认结果正确")
        self.assertEqual(run_service.get_run_task(task["ref"])["status"], "passed")
        dashboard = run_service.get_dashboard("24h")
        self.assertEqual(dashboard["task_count"], 1)
        self.assertEqual(dashboard["results"]["passed"], 1)
        self.assertEqual(dashboard["results"]["pass_rate"], 100.0)

    def test_missing_model_creates_no_task_and_key_is_masked(self) -> None:
        project, first, _ = self._seed_project()
        before = len(run_service.list_run_tasks())
        with patch("backend.services.settings_service.is_agent_configured", return_value=False):
            with self.assertRaises(run_service.ModelNotConfiguredError):
                run_service.create_run_task(
                    project["id"], "不应创建", [{"test_case_id": first["id"]}], 1
                )
        self.assertEqual(len(run_service.list_run_tasks()), before)

        self._configure_agent()
        public = settings_service.list_public_settings()["agent"]
        serialized = json.dumps(public, ensure_ascii=False)
        self.assertTrue(public["api_key_configured"])
        self.assertEqual(public["api_key_hint"], "••••1234")
        self.assertNotIn("secret-1234", serialized)

    def test_http_api_and_spa_deep_link(self) -> None:
        from fastapi.testclient import TestClient
        from backend.api.routes import app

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

            deep_link = client.get(f"/projects/{project_id}")
            self.assertEqual(deep_link.status_code, 200)
            self.assertIn("text/html", deep_link.headers["content-type"])

    def test_scheduler_cancel_keeps_running_and_queued_out_of_failures(self) -> None:
        project, first, second = self._seed_project()
        self._configure_agent()

        def fake_execute(run_id, _tc, cancel_event=None):
            db.write(lambda conn: conn.execute(
                "UPDATE runs SET status='running',phase='observing',started_at=? WHERE id=?",
                (run_service._now(), run_id),
            ))
            cancel_event.wait(2)
            db.write(lambda conn: conn.execute(
                "UPDATE runs SET status='cancelled',phase='completed',finished_at=? WHERE id=?",
                (run_service._now(), run_id),
            ))

        with patch("backend.services.run_executor.execute_run", side_effect=fake_execute):
            task = run_service.create_run_task(
                project["id"],
                "取消测试",
                [{"test_case_id": first["id"]}, {"test_case_id": second["id"]}],
                concurrency=1,
            )
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                states = [r["status"] for r in run_service.get_run_task(task["ref"])["runs"]]
                if "running" in states:
                    break
                time.sleep(0.01)
            self.assertIn("running", states)
            self.assertTrue(run_service.cancel_task(task["ref"]))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                detail = run_service.get_run_task(task["ref"])
                if all(r["status"] == "cancelled" for r in detail["runs"]):
                    break
                time.sleep(0.01)

        self.assertEqual(detail["status"], "cancelled")
        self.assertEqual(detail["result_counts"]["cancelled"], 2)
        self.assertEqual(detail["result_counts"]["failed"], 0)
        self.assertEqual(run_service.get_dashboard("24h")["completed_test_count"], 0)

    def test_restart_recovery_and_css_selector_assertion(self) -> None:
        project, first, second = self._seed_project()
        self._configure_agent()
        with patch("backend.services.batch_executor.start_batch"):
            task = run_service.create_run_task(
                project["id"],
                "重启恢复",
                [{"test_case_id": first["id"]}, {"test_case_id": second["id"]}],
                1,
            )
        first_run = task["run_ids"][0]
        db.write(lambda conn: conn.execute(
            "UPDATE runs SET status='running',phase='acting' WHERE id=?", (first_run,)
        ))
        self.assertEqual(run_service.recover_interrupted_runs(), 1)
        recovered = run_service.get_run_task(task["ref"])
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
        run_id = db.write(lambda conn: conn.execute(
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

        saved = run_service.get_run(run_id)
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
        step = run_service.get_run(run_id)["steps"][0]
        self.assertEqual(step["observation_id"], 3)
        self.assertEqual(step["action_data"]["x"], 0.25)


if __name__ == "__main__":
    unittest.main()
