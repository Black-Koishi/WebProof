"""运行任务 HTTP 接口，包括统一任务和批量视图地址。"""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from backend.application import run_tasks as run_task_commands
from backend.api.schemas import BatchIn, RunTaskIn
from backend.domain.errors import NotFoundError
from backend.persistence.sqlite import run_queries

router = APIRouter(prefix="/api", tags=["run-tasks"])

# ── 统一运行任务接口 ────────────────────────────────

@router.post("/run-tasks", status_code=201)
def create_run_task(body: RunTaskIn) -> dict:
    """创建包含一个或多个测试执行的运行任务。

    Args:
        body: 已经通过接口模型校验的请求体。

    Returns:
        处理得到的结构化数据。
    """
    return run_task_commands.submit(
        body.project_id,
        body.name,
        [case.model_dump(exclude_none=True) for case in body.test_cases],
        body.concurrency,
        body.description,
    )


@router.get("/run-tasks")
def list_run_tasks(project_id: Optional[int] = None, status: Optional[str] = None,
                   q: Optional[str] = None, kind: Optional[str] = None,
                   page: Optional[int] = Query(default=None, ge=1),
                   page_size: Optional[int] = Query(default=None, ge=1, le=100)) -> object:
    """筛选运行任务；提供分页参数时返回分页投影。

    Args:
        project_id: 项目 ID。
        status: 运行状态或查询使用的状态筛选值。
        q: 用于名称等字段的搜索关键词。
        kind: 配置、校验或模型能力的类型。
        page: 从 1 开始的页码。
        page_size: 每页返回的记录数。

    Returns:
        符合查询条件的结果列表。
    """
    if page is not None or page_size is not None:
        return run_queries.list_tasks_page(
            project_id=project_id, status=status, q=q, kind=kind,
            page=page or 1, page_size=page_size or 20,
        )
    return run_queries.list_tasks(project_id=project_id, status=status, q=q, kind=kind)


@router.get("/run-tasks/{task_ref}")
def get_run_task(task_ref: str, page: Optional[int] = Query(default=None, ge=1),
                 page_size: Optional[int] = Query(default=None, ge=1, le=100),
                 status: Optional[str] = None) -> dict:
    """返回运行任务及其子执行，可选分页和状态筛选。

    Args:
        task_ref: 运行任务的稳定引用。
        page: 从 1 开始的页码。
        page_size: 每页返回的记录数。
        status: 运行状态或查询使用的状态筛选值。

    Returns:
        处理得到的结构化数据。
    """
    result = (
        run_queries.get_task_page(
            task_ref, page=page or 1, page_size=page_size or 20, status=status,
        )
        if page is not None or page_size is not None or status is not None
        else run_queries.get_task(task_ref)
    )
    if result is None:
        raise NotFoundError("运行任务不存在")
    return result


@router.post("/run-tasks/{task_ref}/cancel")
def cancel_run_task(task_ref: str) -> dict:
    """取消仍在排队或运行的任务，并保留已完成结果。

    Args:
        task_ref: 运行任务的稳定引用。

    Returns:
        处理得到的结构化数据。
    """
    if not run_task_commands.cancel(task_ref):
        raise HTTPException(409, detail={"code": "NOT_RUNNING", "message": "运行任务已结束或不存在"})
    return {"ref": task_ref, "status": "cancelled"}


# ── 批量视图 HTTP 地址 ──────────────────────────────
# 这些现有公开地址与统一 Run Task Module 共用同一套业务逻辑。
@router.post("/batches", status_code=201)
def create_batch(body: BatchIn) -> dict:
    """通过批量参数形式创建运行任务。

    Args:
        body: 已经通过接口模型校验的请求体。

    Returns:
        处理得到的结构化数据。
    """
    return run_task_commands.submit_batch(**body.model_dump())


@router.get("/batches")
def list_batches(project_id: Optional[int] = None) -> list[dict]:
    """返回批量视图下的运行任务。

    Args:
        project_id: 项目 ID。

    Returns:
        处理得到的结构化数据列表。
    """
    return run_queries.list_batches(project_id)


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int) -> dict:
    """按数字主键返回批量任务详情。

    Args:
        batch_id: 运行任务的历史数字 ID。

    Returns:
        处理得到的结构化数据。
    """
    result = run_queries.get_batch(batch_id)
    if result is None:
        raise NotFoundError("批量任务不存在")
    return result


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(batch_id: int) -> dict:
    """按数字主键取消批量任务。

    Args:
        batch_id: 运行任务的历史数字 ID。

    Returns:
        处理得到的结构化数据。
    """
    if not run_task_commands.cancel(f"task-{batch_id}"):
        raise HTTPException(409, detail={"code": "NOT_RUNNING", "message": "任务已结束或不存在"})
    return {"id": batch_id, "status": "cancelled"}
