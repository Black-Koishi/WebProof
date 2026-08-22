"""工作台和全局统计的 SQLite 只读投影。"""
from __future__ import annotations

from backend.persistence.sqlite import database, run_queries

# ── 全局统计 ────────────────────────────────────────

def global_stats() -> dict:
    """返回项目、测试、任务和执行的全局数量。

    Returns:
        处理得到的结构化数据。
    """
    def _query(conn):
        """在同一连接内完成轻量聚合。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        def one(sql: str, *params):
            """读取单值 COUNT 查询结果。

            Args:
                sql: 要执行的参数化 SQL。
                params: 绑定到 SQL 占位符的参数。

            Returns:
                供外层持久化操作继续处理的查询或写入结果。
            """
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
    return database.query(_query)


# ── 工作台时间窗投影 ────────────────────────────────

def dashboard(period: str, cutoff: str) -> dict:
    """生成指定时间窗的结果、关注项和近期任务。

    Args:
        period: 工作台统计时间周期。
        cutoff: 统计或恢复任务使用的时间边界。

    Returns:
        处理得到的结构化数据。
    """
    def _counts(conn):
        """聚合时间窗内正式结果与新建任务数量。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            时间窗内的正式结果数量、任务数量和通过率。
        """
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

    results, task_count = database.query(_counts)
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
