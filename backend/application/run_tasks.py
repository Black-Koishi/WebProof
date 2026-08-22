"""运行任务命令：提交、取消与服务重启恢复。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from backend.application.system_capacity import MAX_CONCURRENCY, get_system_capacity
from backend.domain.errors import ConflictError, ModelNotConfiguredError, NotFoundError
from backend.domain.run_task import make_run_snapshot
from backend.persistence.sqlite import catalog_store, run_store

# ── 提交前准备 ──────────────────────────────────────

def _now() -> str:
    """返回数据库统一使用的本地时间字符串。

    Returns:
        处理得到的文本。
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _apply_override(test_case: dict, config: Optional[dict]) -> dict:
    """将本次运行限制覆盖到测试默认配置的副本上。

    Args:
        test_case: 测试用例当前定义。
        config: 模型或执行配置。

    Returns:
        处理得到的结构化数据。
    """
    result = dict(test_case)
    for key in ("timeout", "max_steps"):
        value = (config or {}).get(key)
        if value is not None:
            result[key] = int(value)
    return result


# ── 运行任务命令 ────────────────────────────────────

def submit(project_id: int, name: str, test_items: list[dict], concurrency: int = 1,
           description: str = "") -> dict:
    """校验选择、冻结快照、持久化任务，并交给调度器执行。

    Args:
        project_id: 项目 ID。
        name: 领域对象的显示名称。
        test_items: 测试选择及逐项运行限制。
        concurrency: 运行任务允许的并行执行数。
        description: 领域对象的补充说明。

    Returns:
        处理得到的结构化数据。
    """
    from backend.services.settings_service import is_agent_configured
    if not is_agent_configured():
        raise ModelNotConfiguredError("请先配置 Agent 模型")
    project = catalog_store.get_project(project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    if project.get("archived_at"):
        raise ConflictError("已归档项目不能发起运行")
    if not test_items:
        raise ValueError("至少选择一个测试")

    prepared: list[dict] = []
    seen: set[int] = set()
    for spec in test_items:
        test_case_id = int(spec["test_case_id"])
        if test_case_id in seen:
            continue
        seen.add(test_case_id)
        test_case = catalog_store.get_test_case(test_case_id)
        if test_case is None or test_case["project_id"] != project_id:
            raise ValueError(f"test_case {test_case_id} 不属于项目 {project_id}")
        if test_case.get("archived_at"):
            raise ConflictError(f"测试“{test_case['name']}”已归档")
        prepared.append(_apply_override(test_case, spec))

    now = _now()
    task_name = name.strip() or (
        prepared[0]["name"] if len(prepared) == 1 else f"批量运行 {now}"
    )
    capacity = get_system_capacity()
    if capacity["max_concurrency"] < MAX_CONCURRENCY:
        concurrency = min(max(1, concurrency), capacity["max_concurrency"])
    concurrency = max(1, concurrency)
    persisted = [
        {
            "id": item["id"],
            "timeout": item["timeout"],
            "max_steps": item["max_steps"],
            "snapshot": make_run_snapshot(item),
            "test_case": item,
        }
        for item in prepared
    ]
    task_id, run_items = run_store.create_task(
        project_id, task_name, description.strip(), persisted, concurrency, now,
    )

    from backend.services.batch_executor import start_batch
    start_batch(task_id, run_items, concurrency)
    return {
        "ref": f"task-{task_id}",
        "id": task_id,
        "kind": "single" if len(run_items) == 1 else "batch",
        "name": task_name,
        "project_id": project_id,
        "status": "running",
        "run_ids": [run_id for run_id, _ in run_items],
        "primary_run_id": run_items[0][0] if len(run_items) == 1 else None,
    }


def submit_batch(project_id: int, name: str, test_case_ids: list[int],
                 concurrency: int = 1, description: str = "",
                 run_configs: Optional[dict] = None) -> dict:
    """把旧批量参数转换为统一运行任务输入。

    Args:
        project_id: 项目 ID。
        name: 领域对象的显示名称。
        test_case_ids: 需要运行的测试用例 ID 列表。
        concurrency: 运行任务允许的并行执行数。
        description: 领域对象的补充说明。
        run_configs: 按测试用例提供的运行限制覆盖。

    Returns:
        处理得到的结构化数据。
    """
    configs = run_configs or {}
    items = [
        {"test_case_id": test_case_id,
         **(configs.get(str(test_case_id)) or configs.get(test_case_id) or {})}
        for test_case_id in test_case_ids
    ]
    return submit(project_id, name, items, concurrency, description)


def submit_single(test_case_id: int, timeout: Optional[int] = None,
                  max_steps: Optional[int] = None) -> dict:
    """创建只包含一个测试执行的运行任务。

    Args:
        test_case_id: 测试用例 ID。
        timeout: 允许执行的最长时间，单位为秒。
        max_steps: 允许执行的最大动作步数。

    Returns:
        处理得到的结构化数据。
    """
    test_case = catalog_store.get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    item = {"test_case_id": test_case_id}
    if timeout is not None:
        item["timeout"] = timeout
    if max_steps is not None:
        item["max_steps"] = max_steps
    task = submit(test_case["project_id"], test_case["name"], [item], 1, "")
    return {
        "id": task["primary_run_id"],
        "test_case_id": test_case_id,
        "status": "queued",
        "task_ref": task["ref"],
    }


def cancel(ref: str) -> bool:
    """按统一任务引用取消任务或兼容的历史单次执行。

    Args:
        ref: 运行任务或数据对象的稳定引用。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    from backend.services.batch_executor import cancel_batch
    if ref.startswith("task-"):
        try:
            return cancel_batch(int(ref.removeprefix("task-")))
        except ValueError:
            return False
    if not ref.startswith("run-"):
        return False
    try:
        run_id = int(ref.removeprefix("run-"))
    except ValueError:
        return False
    lifecycle = run_store.run_lifecycle(run_id)
    if lifecycle is None or lifecycle["status"] not in ("queued", "running"):
        return False
    if lifecycle["batch_id"]:
        return cancel_batch(lifecycle["batch_id"])
    return run_store.cancel_legacy_run(run_id, _now())


def recover_interrupted() -> int:
    """服务启动时收尾上次进程遗留的非终态执行。

    Returns:
        处理得到的整数。
    """
    return run_store.recover_interrupted(_now())
