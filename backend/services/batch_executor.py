"""运行任务调度：预建 queued 子执行、并发派发与可区分的取消语义。"""
from __future__ import annotations

import threading
from datetime import datetime

from backend.domain.run_task import aggregate_task_status
from backend.persistence.sqlite import run_store
from backend.services import run_executor

# ── 调度上下文 ──────────────────────────────────────

def _now() -> str:
    """返回调度持久化使用的本地时间字符串。

    Returns:
        处理得到的文本。
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class BatchContext:
    """单个运行任务的进程内调度上下文。"""

    def __init__(self, batch_id: int, run_items: list[tuple[int, dict]], concurrency: int):
        """保存任务、待执行项、并发限制和共享取消信号。

        Args:
            batch_id: 运行任务的历史数字 ID。
            run_items: 创建运行任务使用的子执行数据。
            concurrency: 运行任务允许的并行执行数。
        """
        self.batch_id = batch_id
        self.run_items = run_items
        self.concurrency = max(1, concurrency)
        self.cancel_event = threading.Event()


_batches: dict[int, BatchContext] = {}
_lock = threading.Lock()

# ── 任务调度命令 ────────────────────────────────────

def start_batch(batch_id: int, run_items: list[tuple[int, dict]], concurrency: int) -> None:
    """启动已经预建子 run 的任务调度线程。

    Args:
        batch_id: 运行任务的历史数字 ID。
        run_items: 创建运行任务使用的子执行数据。
        concurrency: 运行任务允许的并行执行数。

    Returns:
        无返回值。
    """
    ctx = BatchContext(batch_id, run_items, concurrency)
    with _lock:
        _batches[batch_id] = ctx
    threading.Thread(target=_run_batch, args=(ctx,), daemon=True).start()


def cancel_batch(batch_id: int) -> bool:
    """取消任务：完成项保留，queued 立即标取消，running 在下一护栏点退出。

    Args:
        batch_id: 运行任务的历史数字 ID。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    with _lock:
        ctx = _batches.get(batch_id)
    if ctx is None:
        if run_store.task_status(batch_id) != "running":
            return False
    else:
        ctx.cancel_event.set()
    return run_store.cancel_task(batch_id, _now())


def _run_batch(ctx: BatchContext) -> None:
    """信号量控制并发；每个子 run 使用任务创建时已经冻结的配置。

    Args:
        ctx: 当前 LangGraph 节点上下文。

    Returns:
        无返回值。
    """
    sem = threading.Semaphore(ctx.concurrency)
    threads: list[threading.Thread] = []

    def worker(run_id: int, tc: dict) -> None:
        """执行单个子项，并确保异常时也归还并发许可。

        Args:
            run_id: 测试执行 ID。
            tc: 当前测试用例数据。

        Returns:
            无返回值。
        """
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
    """把子执行状态聚合为运行任务状态。

    Args:
        statuses: 允许匹配的状态集合。
        cancelled: 用于判断运行是否已取消的回调。

    Returns:
        处理得到的文本。
    """
    return aggregate_task_status(statuses, cancelled=cancelled)


def recompute_batch_status(batch_id: int) -> str:
    """人工复核后重新计算任务状态。

    Args:
        batch_id: 运行任务的历史数字 ID。

    Returns:
        处理得到的文本。
    """
    return run_store.recompute_task_status(batch_id, _now())


def _finalize_batch(ctx: BatchContext) -> None:
    """等待所有已派发线程收尾后写最终任务状态。

    Args:
        ctx: 当前 LangGraph 节点上下文。

    Returns:
        无返回值。
    """
    run_store.finalize_task(
        ctx.batch_id, cancelled=ctx.cancel_event.is_set(), finished_at=_now(),
    )
