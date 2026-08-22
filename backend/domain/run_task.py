"""运行任务与测试执行的状态规则。"""
from __future__ import annotations

from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    REVIEW = "review"
    ERROR = "error"
    CANCELLED = "cancelled"


class TaskStatus(StrEnum):
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    REVIEW = "review"
    ERROR = "error"
    PARTIAL = "partial"
    CANCELLED = "cancelled"


TERMINAL_RUN_STATUSES = frozenset({
    RunStatus.PASSED,
    RunStatus.FAILED,
    RunStatus.ERROR,
    RunStatus.CANCELLED,
})

_RUN_TRANSITIONS = {
    RunStatus.QUEUED: frozenset({RunStatus.RUNNING, RunStatus.ERROR, RunStatus.CANCELLED}),
    RunStatus.RUNNING: frozenset({
        RunStatus.PASSED,
        RunStatus.FAILED,
        RunStatus.REVIEW,
        RunStatus.ERROR,
        RunStatus.CANCELLED,
    }),
    RunStatus.REVIEW: frozenset({RunStatus.PASSED, RunStatus.FAILED}),
}


def can_transition_run(current: str | RunStatus, target: str | RunStatus) -> bool:
    """返回测试执行是否允许从 current 进入 target。

    Args:
        current: 当前已经生效的值。
        target: 期望写入或匹配的目标值。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    try:
        source = RunStatus(current)
        destination = RunStatus(target)
    except ValueError:
        return False
    return destination in _RUN_TRANSITIONS.get(source, frozenset())


def aggregate_task_status(statuses: list[str | RunStatus], *, cancelled: bool = False) -> str:
    """由全部子执行状态确定运行任务状态。

    Args:
        statuses: 允许匹配的状态集合。
        cancelled: 用于判断运行是否已取消的回调。

    Returns:
        处理得到的文本。
    """
    values = [RunStatus(status) for status in statuses]
    if cancelled or any(status == RunStatus.CANCELLED for status in values):
        return TaskStatus.CANCELLED.value
    if not values or any(status in (RunStatus.QUEUED, RunStatus.RUNNING) for status in values):
        return TaskStatus.RUNNING.value
    if all(status == RunStatus.PASSED for status in values):
        return TaskStatus.PASSED.value
    if all(status == RunStatus.REVIEW for status in values):
        return TaskStatus.REVIEW.value
    if all(status == RunStatus.FAILED for status in values):
        return TaskStatus.FAILED.value
    if all(status == RunStatus.ERROR for status in values):
        return TaskStatus.ERROR.value
    if any(status == RunStatus.REVIEW for status in values) and not any(
        status in (RunStatus.FAILED, RunStatus.ERROR) for status in values
    ):
        return TaskStatus.REVIEW.value
    return TaskStatus.PARTIAL.value


def make_run_snapshot(test_case: dict) -> dict:
    """冻结测试执行所需的项目和测试定义。

    Args:
        test_case: 测试用例当前定义。

    Returns:
        处理得到的结构化数据。
    """
    return {
        "project_id": test_case.get("project_id"),
        "project_name": test_case.get("project_name", ""),
        "base_url": test_case.get("base_url", ""),
        "revision": test_case.get("revision", 1),
        "name": test_case["name"],
        "start_url": test_case["start_url"],
        "goal": test_case["goal"],
        "assertions": test_case.get("assertions") or [],
        "max_steps": test_case.get("max_steps", 25),
        "timeout": test_case.get("timeout", 120),
    }
