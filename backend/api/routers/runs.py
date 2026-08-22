from typing import Optional

from fastapi import APIRouter, Query

from backend.api.schemas import ReviewIn, RunIn
from backend.domain.errors import NotFoundError
from backend.services import run_service

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.post("", status_code=201)
def start_run(body: RunIn) -> dict:
    return run_service.start_run(body.test_case_id, body.timeout, body.max_steps)


@router.get("")
def list_runs(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
              status: Optional[str] = None, batch_id: Optional[int] = None,
              q: Optional[str] = None,
              page: Optional[int] = Query(default=None, ge=1),
              page_size: Optional[int] = Query(default=None, ge=1, le=100)) -> object:
    if page is not None or page_size is not None:
        return run_service.list_runs_page(
            test_case_id, project_id, status, batch_id, q,
            page=page or 1, page_size=page_size or 20,
        )
    return run_service.list_runs(test_case_id, project_id, status, batch_id, q)


@router.get("/{run_id}")
def get_run(run_id: int) -> dict:
    result = run_service.get_run(run_id)
    if result is None:
        raise NotFoundError("运行不存在")
    return result


@router.post("/{run_id}/review")
def review_run(run_id: int, body: ReviewIn) -> dict:
    return run_service.review_run(run_id, body.verdict, body.note)
