"""批次执行调度：队列 + 并发信号量 + 取消。

- start_batch：起一个调度线程，为每个 test_case 并发派发一个 run
  （信号量控制并发度，跑完一个补一个）
- cancel_batch：设置取消事件——running 的 run 下一步即中断（置 error），
  pending 的 run 不再派发；全部收尾后批次状态聚合为 cancelled
- 全部完成后聚合状态：全 passed → passed，否则 partial（策略：跑完所有，不停）
"""
import threading
from datetime import datetime

from backend.infra import db
from backend.services import run_executor


class BatchContext:
    """一个批次的执行上下文（调度状态只存内存，进程重启即失，可接受）。"""

    def __init__(self, batch_id: int, tc_list: list[dict], concurrency: int,
                 run_configs: dict | None = None):
        self.batch_id = batch_id
        self.tc_list = tc_list
        self.concurrency = max(1, concurrency)
        self.run_configs = run_configs or {}  # {tc_id_str: {timeout?, max_steps?}}
        self.cancel_event = threading.Event()
        self.finished = 0


_batches: dict[int, BatchContext] = {}
_lock = threading.Lock()


def start_batch(batch_id: int, tc_list: list[dict], concurrency: int,
                run_configs: dict | None = None) -> None:
    """启动批次调度线程（并发派发每个 tc 一个 run，应用各自的配置覆盖）。"""
    ctx = BatchContext(batch_id, tc_list, concurrency, run_configs)
    with _lock:
        _batches[batch_id] = ctx
    t = threading.Thread(target=_run_batch, args=(ctx,), daemon=True)
    t.start()


def cancel_batch(batch_id: int) -> bool:
    """取消批次：设置取消事件（running 的 run 下一步即中断，pending 不再派发）。"""
    with _lock:
        ctx = _batches.get(batch_id)
    if ctx is None:
        return False
    ctx.cancel_event.set()
    return True


def _run_batch(ctx: BatchContext) -> None:
    """调度循环：信号量控制并发，跑完一个补一个；全部完成后聚合状态。"""
    sem = threading.Semaphore(ctx.concurrency)
    threads: list[threading.Thread] = []

    def worker(tc: dict) -> None:
        """单个用例：跑一个 run（应用该用例的配置覆盖，可被取消事件中断）。"""
        try:
            if not ctx.cancel_event.is_set():
                cfg = ctx.run_configs.get(str(tc["id"]))
                run_executor.execute_run_in_batch(
                    tc, ctx.batch_id, ctx.cancel_event,
                    config_override=cfg,
                )
        finally:
            with _lock:
                ctx.finished += 1
            sem.release()

    for tc in ctx.tc_list:
        sem.acquire()  # 阻塞直到有并发空位
        if ctx.cancel_event.is_set():
            sem.release()
            continue
        t = threading.Thread(target=worker, args=(tc,), daemon=True)
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    _finalize_batch(ctx)
    with _lock:
        _batches.pop(ctx.batch_id, None)


def _finalize_batch(ctx: BatchContext) -> None:
    """聚合批次状态：cancelled / 全 passed / partial。"""
    if ctx.cancel_event.is_set():
        status = "cancelled"
    else:
        row = db.query(lambda conn: conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN status = 'passed' THEN 1 ELSE 0 END) AS passed "
            "FROM runs WHERE batch_id = ?",
            (ctx.batch_id,),
        ).fetchone())
        total = row["total"] or 0
        passed = row["passed"] or 0
        status = "passed" if total > 0 and passed == total else "partial"
    db.write(lambda conn: conn.execute(
        "UPDATE test_batches SET status = ?, finished_at = ? WHERE id = ?",
        (status, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ctx.batch_id),
    ))
