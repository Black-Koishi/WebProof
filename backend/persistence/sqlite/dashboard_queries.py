"""工作台和全局统计的 SQLite 只读投影。"""
from __future__ import annotations

from backend.infra import db
from backend.persistence.sqlite import run_queries


def global_stats() -> dict:
    def _query(conn):
        def one(sql: str, *params):
            return conn.execute(sql, params).fetchone()[0]
        rows = conn.execute(
            "SELECT status,COUNT(*) n FROM runs WHERE status NOT IN "
            "('queued','running','cancelled') GROUP BY status"
        ).fetchall()
        return {
            "projects": one("SELECT COUNT(*) FROM projects WHERE archived_at IS NULL"),
            "test_cases": one("SELECT COUNT(*) FROM test_cases WHERE archived_at IS NULL"),
            "batches": one("SELECT COUNT(*) FROM test_batches"),
            "runs": one("SELECT COUNT(*) FROM runs"),
            "running_batches": one("SELECT COUNT(*) FROM test_batches WHERE status='running'"),
            "running_runs": one("SELECT COUNT(*) FROM runs WHERE status='running'"),
            "case_status": {row["status"]: row["n"] for row in rows},
        }
    return db.query(_query)


def dashboard(period: str, cutoff: str) -> dict:
    def _counts(conn):
        result_rows = conn.execute(
            "SELECT status,COUNT(*) n FROM runs WHERE finished_at>=? "
            "AND status IN ('passed','failed','review','error') GROUP BY status",
            (cutoff,),
        ).fetchall()
        results = {"passed": 0, "failed": 0, "review": 0, "error": 0}
        for row in result_rows:
            results[row["status"]] = row["n"]
        task_count = conn.execute(
            "SELECT COUNT(*) FROM test_batches WHERE created_at>=?", (cutoff,)
        ).fetchone()[0] + conn.execute(
            "SELECT COUNT(*) FROM runs WHERE batch_id IS NULL "
            "AND COALESCE(created_at,started_at)>=?", (cutoff,),
        ).fetchone()[0]
        return results, task_count

    results, task_count = db.query(_counts)
    completed = sum(results.values())
    all_runs = run_queries.list_runs()
    all_tasks = run_queries.list_tasks()
    return {
        "period": period,
        "task_count": task_count,
        "completed_test_count": completed,
        "results": {
            **results,
            "pass_rate": round(results["passed"] / completed * 100, 1) if completed else None,
        },
        "active_tasks": [task for task in all_tasks if task["status"] == "running"][:5],
        "attention": [
            run for run in all_runs if run["status"] in ("failed", "review", "error")
        ][:5],
        "recent_tasks": all_tasks[:6],
    }
