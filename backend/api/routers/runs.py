"""测试执行 HTTP 接口：单次入口、执行查询与人工复核。"""
from typing import Optional

from fastapi import APIRouter, Query

from backend.application import reviews
from backend.application import run_tasks as run_task_commands
from backend.api.schemas import ReviewIn, RunIn
from backend.domain.errors import NotFoundError
from backend.persistence.sqlite import run_queries

router = APIRouter(prefix="/api/runs", tags=["runs"])

# ── 测试执行命令与查询 ──────────────────────────────

@router.post("", status_code=201)
def start_run(body: RunIn) -> dict:
    """创建只含一个测试的运行任务。"""
    return run_task_commands.submit_single(body.test_case_id, body.timeout, body.max_steps)


@router.get("")
def list_runs(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
              status: Optional[str] = None, batch_id: Optional[int] = None,
              q: Optional[str] = None,
              page: Optional[int] = Query(default=None, ge=1),
              page_size: Optional[int] = Query(default=None, ge=1, le=100)) -> object:
    """按用例、项目、任务或状态查询测试执行。"""
    if page is not None or page_size is not None:
        return run_queries.list_runs_page(
            test_case_id, project_id, status, batch_id, q,
            page=page or 1, page_size=page_size or 20,
        )
    return run_queries.list_runs(test_case_id, project_id, status, batch_id, q)


@router.get("/{run_id}")
def get_run(run_id: int) -> dict:
    """返回执行详情、步骤、快照、证据和裁决。"""
    result = run_queries.get_run(run_id)
    if result is None:
        raise NotFoundError("运行不存在")
    return result


@router.post("/{run_id}/review")
def review_run(run_id: int, body: ReviewIn) -> dict:
    """人工结案一个处于待复核状态的执行。"""
    return reviews.review_run(run_id, body.verdict, body.note)
