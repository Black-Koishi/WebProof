"""运行任务、测试执行和人工复核的 SQLite 持久化。"""
from __future__ import annotations

import json
from typing import Any, Optional

from backend.domain.errors import ConflictError, NotFoundError
from backend.domain.run_task import RunStatus, aggregate_task_status
from backend.persistence.sqlite import database

# ── 任务与子执行创建 ────────────────────────────────

def create_task(project_id: int, name: str, description: str, test_runs: list[dict],
                concurrency: int, created_at: str) -> tuple[int, list[tuple[int, dict]]]:
    """在一个事务中创建运行任务及全部 queued 子执行。

    Args:
        project_id: 项目 ID。
        name: 领域对象的显示名称。
        description: 领域对象的补充说明。
        test_runs: 属于同一运行任务的测试执行集合。
        concurrency: 运行任务允许的并行执行数。
        created_at: 记录创建时间。

    Returns:
        按函数约定排列的结果元组。
    """
    test_case_ids = [item["id"] for item in test_runs]
    configs = {
        str(item["id"]): {
            "timeout": item["timeout"],
            "max_steps": item["max_steps"],
        }
        for item in test_runs
    }

    def _write(conn):
        """共享事务，保证任务与全部 queued 子执行同时出现。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        task = conn.execute(
            "INSERT INTO test_batches (project_id,name,description,test_case_ids,concurrency,"
            "run_configs_json,status,created_at) VALUES (?,?,?,?,?,?,'running',?)",
            (
                project_id,
                name,
                description,
                json.dumps(test_case_ids),
                max(1, concurrency),
                json.dumps(configs, ensure_ascii=False),
                created_at,
            ),
        )
        batch_id = task.lastrowid
        children: list[tuple[int, dict]] = []
        for item in test_runs:
            run = conn.execute(
                "INSERT INTO runs (test_case_id,batch_id,status,phase,created_at,tc_snapshot_json) "
                "VALUES (?,?,'queued','queued',?,?)",
                (
                    item["id"],
                    batch_id,
                    created_at,
                    json.dumps(item["snapshot"], ensure_ascii=False),
                ),
            )
            children.append((run.lastrowid, item["test_case"]))
        return batch_id, children

    return database.write(_write)


def claim_run(run_id: int, started_at: str) -> bool:
    """原子领取 queued 执行；已取消或已结束的执行不会重新启动。

    Args:
        run_id: 测试执行 ID。
        started_at: 测试执行开始时间。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    return database.write(lambda conn: conn.execute(
        "UPDATE runs SET status='running',phase='opening',started_at=? "
        "WHERE id=? AND status='queued'",
        (started_at, run_id),
    ).rowcount > 0)


def cancel_queued_run(run_id: int, finished_at: str) -> bool:
    """取消尚未被工作线程领取的执行。

    Args:
        run_id: 测试执行 ID。
        finished_at: 测试执行结束时间。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    return database.write(lambda conn: conn.execute(
        "UPDATE runs SET status='cancelled',phase='completed',finished_at=? "
        "WHERE id=? AND status='queued'",
        (finished_at, run_id),
    ).rowcount > 0)


def complete_run(run_id: int, record: dict[str, Any]) -> bool:
    """原子写入最终结果；只允许仍为 running 的执行完成。

    Args:
        run_id: 测试执行 ID。
        record: 当前要转换或保存的结构化记录。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    status = RunStatus(record["status"])
    if status not in {
        RunStatus.PASSED,
        RunStatus.FAILED,
        RunStatus.REVIEW,
        RunStatus.ERROR,
        RunStatus.CANCELLED,
    }:
        raise ValueError(f"非法的测试执行终态: {status.value}")

    def _write(conn):
        """只更新 running 行，防止迟到线程覆盖取消结果。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        cur = conn.execute(
            "UPDATE runs SET status=?,phase='completed',finished_at=?,duration=?,"
            "metrics_json=?,fail_reason=?,failure_code=?,judgment_json=?,oracle_json=?,"
            "screenshots_json=?,assertions_json=? WHERE id=? AND status='running'",
            (
                status.value,
                record["finished_at"],
                record.get("duration"),
                json.dumps(record.get("metrics") or {}, ensure_ascii=False),
                record.get("fail_reason") or "",
                record.get("failure_code") or "",
                json.dumps(record.get("judgment") or {}, ensure_ascii=False),
                json.dumps(record.get("oracle") or {}, ensure_ascii=False),
                json.dumps(record.get("screenshots") or [], ensure_ascii=False),
                json.dumps(record.get("assertions") or {}, ensure_ascii=False),
                run_id,
            ),
        )
        return cur.rowcount > 0

    return database.write(_write)


def mark_run_error(run_id: int, *, finished_at: str, reason: str,
                   failure_code: str, judgment: dict) -> bool:
    """记录执行基础设施错误，但不覆盖已取消或其他终态。

    Args:
        run_id: 测试执行 ID。
        finished_at: 测试执行结束时间。
        reason: 当前状态或判断的原因。
        failure_code: 结构化失败原因代码。
        judgment: 最终裁决的结构化详情。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    return database.write(lambda conn: conn.execute(
        "UPDATE runs SET status='error',phase='completed',finished_at=?,fail_reason=?,"
        "failure_code=?,judgment_json=? WHERE id=? AND status IN ('queued','running')",
        (finished_at, reason, failure_code,
         json.dumps(judgment, ensure_ascii=False), run_id),
    ).rowcount > 0)


def set_phase(run_id: int, phase: str) -> bool:
    """更新运行中执行的实时阶段。

    Args:
        run_id: 测试执行 ID。
        phase: 测试执行当前阶段。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    return database.write(lambda conn: conn.execute(
        "UPDATE runs SET phase=? WHERE id=? AND status='running'", (phase, run_id)
    ).rowcount > 0)


def append_step(run_id: int, step: dict[str, Any], metrics: dict[str, Any]) -> None:
    """在一个事务中追加执行步骤并刷新实时指标。

    Args:
        run_id: 测试执行 ID。
        step: 当前执行步骤。
        metrics: 本次执行产生的模型与动作指标。

    Returns:
        无返回值。
    """
    def _write(conn):
        """共享事务，保证步骤轨迹与实时指标同步。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        conn.execute(
            "INSERT INTO run_steps (run_id,seq,action,element_id,target_element_id,"
            "observation_id,action_data_json,text,url,status,reason,screenshot_path,state_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                run_id,
                step["seq"],
                step["action"],
                step.get("element_id"),
                step.get("target_element_id"),
                step.get("observation_id"),
                json.dumps(step.get("action_data") or {}, ensure_ascii=False),
                step.get("text"),
                step.get("url") or "",
                step.get("status") or "ok",
                step.get("reason") or "",
                step.get("screenshot_path") or "",
                json.dumps(step.get("semantic") or {}, ensure_ascii=False),
            ),
        )
        conn.execute(
            "UPDATE runs SET metrics_json=? WHERE id=?",
            (json.dumps(metrics, ensure_ascii=False), run_id),
        )
    database.write(_write)


def task_status(batch_id: int) -> Optional[str]:
    """读取任务当前聚合状态。

    Args:
        batch_id: 运行任务的历史数字 ID。

    Returns:
        处理结果；没有可用结果时返回 `None`。
    """
    row = database.query(lambda conn: conn.execute(
        "SELECT status FROM test_batches WHERE id=?", (batch_id,)
    ).fetchone())
    return row["status"] if row else None


def run_lifecycle(run_id: int) -> Optional[dict]:
    """读取取消命令所需的父任务和执行状态。

    Args:
        run_id: 测试执行 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    row = database.query(lambda conn: conn.execute(
        "SELECT batch_id,status FROM runs WHERE id=?", (run_id,)
    ).fetchone())
    return dict(row) if row else None


def cancel_legacy_run(run_id: int, finished_at: str) -> bool:
    """取消没有运行任务父记录的历史单次执行。

    Args:
        run_id: 测试执行 ID。
        finished_at: 测试执行结束时间。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    return database.write(lambda conn: conn.execute(
        "UPDATE runs SET status='cancelled',phase='completed',finished_at=? "
        "WHERE id=? AND batch_id IS NULL AND status IN ('queued','running')",
        (finished_at, run_id),
    ).rowcount > 0)


# ── 任务取消与聚合 ──────────────────────────────────

def cancel_task(batch_id: int, finished_at: str) -> bool:
    """取消任务并立即取消尚未开始的子执行。

    Args:
        batch_id: 运行任务的历史数字 ID。
        finished_at: 测试执行结束时间。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    def _write(conn):
        """同时取消任务与全部未开始子执行。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        batch = conn.execute(
            "SELECT status FROM test_batches WHERE id=?", (batch_id,)
        ).fetchone()
        if batch is None or batch["status"] != "running":
            return False
        conn.execute(
            "UPDATE runs SET status='cancelled',phase='completed',finished_at=? "
            "WHERE batch_id=? AND status='queued'",
            (finished_at, batch_id),
        )
        conn.execute(
            "UPDATE test_batches SET status='cancelled',finished_at=COALESCE(finished_at,?) "
            "WHERE id=? AND status='running'",
            (finished_at, batch_id),
        )
        return True
    return database.write(_write)


def _recompute_task_status(conn, batch_id: int, now: str) -> str:
    """在调用方事务内根据全部子执行重算任务状态。

    Args:
        conn: 当前 SQLite 数据库连接。
        batch_id: 运行任务的历史数字 ID。
        now: 当前时间的 ISO 8601 字符串。

    Returns:
        处理得到的文本。
    """
    batch = conn.execute(
        "SELECT status FROM test_batches WHERE id=?", (batch_id,)
    ).fetchone()
    if batch is None:
        return ""
    statuses = [row["status"] for row in conn.execute(
        "SELECT status FROM runs WHERE batch_id=? ORDER BY id", (batch_id,)
    ).fetchall()]
    status = aggregate_task_status(statuses, cancelled=batch["status"] == "cancelled")
    conn.execute(
        "UPDATE test_batches SET status=?,finished_at=CASE WHEN ?='running' THEN NULL "
        "ELSE COALESCE(finished_at,?) END WHERE id=?",
        (status, status, now, batch_id),
    )
    return status


def recompute_task_status(batch_id: int, now: str) -> str:
    """开启事务并重算运行任务状态。

    Args:
        batch_id: 运行任务的历史数字 ID。
        now: 当前时间的 ISO 8601 字符串。

    Returns:
        处理得到的文本。
    """
    return database.write(lambda conn: _recompute_task_status(conn, batch_id, now))


def finalize_task(batch_id: int, *, cancelled: bool, finished_at: str) -> str:
    """调度线程收尾后按全部子执行写入最终任务状态。

    Args:
        batch_id: 运行任务的历史数字 ID。
        cancelled: 用于判断运行是否已取消的回调。
        finished_at: 测试执行结束时间。

    Returns:
        处理得到的文本。
    """
    def _write(conn):
        """读取全部子状态并写入最终聚合结果。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        statuses = [row["status"] for row in conn.execute(
            "SELECT status FROM runs WHERE batch_id=? ORDER BY id", (batch_id,)
        ).fetchall()]
        status = aggregate_task_status(statuses, cancelled=cancelled)
        conn.execute(
            "UPDATE test_batches SET status=?,finished_at=? WHERE id=?",
            (status, finished_at, batch_id),
        )
        return status
    return database.write(_write)


# ── 人工复核与启动恢复 ──────────────────────────────

def review_run(run_id: int, *, verdict: str, note: str, reviewed_at: str) -> Optional[int]:
    """人工复核与所属任务聚合在同一事务中完成。

    Args:
        run_id: 测试执行 ID。
        verdict: 人工复核或机器裁决的目标结论。
        note: 人工复核时填写的可选备注。
        reviewed_at: 人工复核完成时间。

    Returns:
        处理结果；没有可用结果时返回 `None`。
    """
    if verdict not in {RunStatus.PASSED.value, RunStatus.FAILED.value}:
        raise ValueError("人工复核结果必须为 passed 或 failed")

    def _write(conn):
        """原子保存审计记录、主结果和所属任务聚合。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        row = conn.execute(
            "SELECT status,batch_id FROM runs WHERE id=?", (run_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"run {run_id} not found")
        if row["status"] != RunStatus.REVIEW.value:
            raise ConflictError("只有待复核运行可以人工结案")
        conn.execute(
            "INSERT INTO run_reviews (run_id,original_status,verdict,note,reviewed_at) "
            "VALUES (?,'review',?,?,?)",
            (run_id, verdict, note.strip(), reviewed_at),
        )
        conn.execute(
            "UPDATE runs SET status=? WHERE id=? AND status='review'", (verdict, run_id)
        )
        if row["batch_id"]:
            _recompute_task_status(conn, row["batch_id"], reviewed_at)
        return row["batch_id"]

    return database.write(_write)


def recover_interrupted(now: str) -> int:
    """服务重启时收尾已失去执行线程的记录。

    Args:
        now: 当前时间的 ISO 8601 字符串。

    Returns:
        处理得到的整数。
    """
    def _write(conn):
        """统一收尾失去线程的 running、queued 和父任务。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        cur = conn.execute(
            "UPDATE runs SET status='error',phase='completed',finished_at=?,"
            "fail_reason='执行中断：服务重启，后台执行线程已终止',"
            "failure_code='GUARD_EXHAUSTED',"
            "judgment_json='{\"status\":\"error\",\"failure_code\":\"GUARD_EXHAUSTED\","
            "\"reason\":\"执行中断：服务重启，后台执行线程已终止\"}' "
            "WHERE status='running'",
            (now,),
        )
        conn.execute(
            "UPDATE runs SET status='cancelled',phase='completed',finished_at=?,"
            "fail_reason='任务未开始：服务重启后原调度队列已失效' WHERE status='queued'",
            (now,),
        )
        conn.execute(
            "UPDATE test_batches SET status='cancelled',finished_at=? WHERE status='running'",
            (now,),
        )
        return cur.rowcount
    return database.write(_write)
