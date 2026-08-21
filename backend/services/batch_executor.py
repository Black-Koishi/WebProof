"""运行任务调度：预建 queued 子执行、并发派发与可区分的取消语义。"""
from __future__ import annotations

import threading
from datetime import datetime

from backend.infra import db
from backend.services import run_executor


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class BatchContext:
    """单个运行任务的进程内调度上下文。"""

    def __init__(self, batch_id: int, run_items: list[tuple[int, dict]], concurrency: int):
        self.batch_id = batch_id
        self.run_items = run_items
        self.concurrency = max(1, concurrency)
        self.cancel_event = threading.Event()


_batches: dict[int, BatchContext] = {}
_lock = threading.Lock()


def start_batch(batch_id: int, run_items: list[tuple[int, dict]], concurrency: int) -> None:
    """启动已经预建子 run 的任务调度线程。"""
    ctx = BatchContext(batch_id, run_items, concurrency)
    with _lock:
        _batches[batch_id] = ctx
    threading.Thread(target=_run_batch, args=(ctx,), daemon=True).start()


def cancel_batch(batch_id: int) -> bool:
    """取消任务：完成项保留，queued 立即标取消，running 在下一护栏点退出。"""
    with _lock:
        ctx = _batches.get(batch_id)
    if ctx is None:
        row = db.query(lambda conn: conn.execute(
            "SELECT status FROM test_batches WHERE id = ?", (batch_id,)
        ).fetchone())
        if row is None or row["status"] != "running":
            return False
    else:
        ctx.cancel_event.set()

    def _mark(conn):
        conn.execute(
            "UPDATE runs SET status = 'cancelled', phase = 'completed', finished_at = ? "
            "WHERE batch_id = ? AND status = 'queued'",
            (_now(), batch_id),
        )
        conn.execute(
            "UPDATE test_batches SET status = 'cancelled' WHERE id = ? AND status = 'running'",
            (batch_id,),
        )
    db.write(_mark)
    return True


def _run_batch(ctx: BatchContext) -> None:
    """信号量控制并发；每个子 run 使用任务创建时已经冻结的配置。"""
    sem = threading.Semaphore(ctx.concurrency)
    threads: list[threading.Thread] = []

    def worker(run_id: int, tc: dict) -> None:
        try:
            if not ctx.cancel_event.is_set():
                run_executor.execute_run(run_id, tc, cancel_event=ctx.cancel_event)
        finally:
            sem.release()

    for run_id, tc in ctx.run_items:
        if ctx.cancel_event.is_set():
            break
        sem.acquire()
        if ctx.cancel_event.is_set():
            sem.release()
            break
        thread = threading.Thread(target=worker, args=(run_id, tc), daemon=True)
        threads.append(thread)
        thread.start()

    for thread in threads:
        thread.join()

    _finalize_batch(ctx)
    with _lock:
        _batches.pop(ctx.batch_id, None)


def aggregate_status(statuses: list[str], cancelled: bool = False) -> str:
    """把子执行状态聚合为运行任务状态。"""
    if cancelled or any(s == "cancelled" for s in statuses):
        return "cancelled"
    if not statuses or any(s in ("queued", "running") for s in statuses):
        return "running"
    if all(s == "passed" for s in statuses):
        return "passed"
    if all(s == "review" for s in statuses):
        return "review"
    if all(s == "failed" for s in statuses):
        return "failed"
    if all(s == "error" for s in statuses):
        return "error"
    if any(s == "review" for s in statuses) and not any(s in ("failed", "error") for s in statuses):
        return "review"
    return "partial"


def recompute_batch_status(batch_id: int) -> str:
    """人工复核后重新计算任务状态。"""
    def _write(conn):
        batch = conn.execute(
            "SELECT status FROM test_batches WHERE id = ?", (batch_id,)
        ).fetchone()
        if batch is None:
            return ""
        statuses = [r["status"] for r in conn.execute(
            "SELECT status FROM runs WHERE batch_id = ? ORDER BY id", (batch_id,)
        ).fetchall()]
        status = aggregate_status(statuses, cancelled=batch["status"] == "cancelled")
        conn.execute(
            "UPDATE test_batches SET status = ?, finished_at = CASE WHEN ? = 'running' "
            "THEN NULL ELSE COALESCE(finished_at, ?) END WHERE id = ?",
            (status, status, _now(), batch_id),
        )
        return status
    return db.write(_write)


def _finalize_batch(ctx: BatchContext) -> None:
    """等待所有已派发线程收尾后写最终任务状态。"""
    def _write(conn):
        statuses = [r["status"] for r in conn.execute(
            "SELECT status FROM runs WHERE batch_id = ? ORDER BY id", (ctx.batch_id,)
        ).fetchall()]
        status = aggregate_status(statuses, cancelled=ctx.cancel_event.is_set())
        conn.execute(
            "UPDATE test_batches SET status = ?, finished_at = ? WHERE id = ?",
            (status, _now(), ctx.batch_id),
        )
    db.write(_write)
