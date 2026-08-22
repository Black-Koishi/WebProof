from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from backend.api.schemas import BatchIn, RunTaskIn
from backend.domain.errors import NotFoundError
from backend.services import run_service

router = APIRouter(prefix="/api", tags=["run-tasks"])


@router.post("/run-tasks", status_code=201)
def create_run_task(body: RunTaskIn) -> dict:
    return run_service.create_run_task(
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
    if page is not None or page_size is not None:
        return run_service.list_run_tasks_page(
            project_id=project_id, status=status, q=q, kind=kind,
            page=page or 1, page_size=page_size or 20,
        )
    return run_service.list_run_tasks(project_id=project_id, status=status, q=q, kind=kind)


@router.get("/run-tasks/{task_ref}")
def get_run_task(task_ref: str, page: Optional[int] = Query(default=None, ge=1),
                 page_size: Optional[int] = Query(default=None, ge=1, le=100),
                 status: Optional[str] = None) -> dict:
    result = (
        run_service.get_run_task_page(
            task_ref, page=page or 1, page_size=page_size or 20, status=status,
        )
        if page is not None or page_size is not None or status is not None
        else run_service.get_run_task(task_ref)
    )
    if result is None:
        raise NotFoundError("运行任务不存在")
    return result


@router.post("/run-tasks/{task_ref}/cancel")
def cancel_run_task(task_ref: str) -> dict:
    if not run_service.cancel_task(task_ref):
        raise HTTPException(409, detail={"code": "NOT_RUNNING", "message": "运行任务已结束或不存在"})
    return {"ref": task_ref, "status": "cancelled"}


# 旧批量入口仅保留兼容；所有新逻辑均进入 Run Task Module。
@router.post("/batches", status_code=201)
def create_batch(body: BatchIn) -> dict:
    return run_service.create_batch(**body.model_dump())


@router.get("/batches")
def list_batches(project_id: Optional[int] = None) -> list[dict]:
    return run_service.list_batches(project_id)


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int) -> dict:
    result = run_service.get_batch(batch_id)
    if result is None:
        raise NotFoundError("批量任务不存在")
    return result


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(batch_id: int) -> dict:
    if not run_service.cancel_batch(batch_id):
        raise HTTPException(409, detail={"code": "NOT_RUNNING", "message": "任务已结束或不存在"})
    return {"id": batch_id, "status": "cancelled"}
