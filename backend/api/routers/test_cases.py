from typing import Optional

from fastapi import APIRouter

from backend.api.schemas import TestCaseCreateIn, TestCaseUpdateIn
from backend.domain.errors import NotFoundError
from backend.services import run_service

router = APIRouter(prefix="/api/test-cases", tags=["test-cases"])


@router.post("", status_code=201)
def create_test_case(body: TestCaseCreateIn) -> dict:
    return run_service.create_test_case(**body.model_dump())


@router.get("")
def list_test_cases(project_id: Optional[int] = None, scope: str = "active") -> list[dict]:
    return run_service.list_test_cases(project_id=project_id, scope=scope)


@router.get("/{test_case_id}")
def get_test_case(test_case_id: int) -> dict:
    result = run_service.get_test_case(test_case_id)
    if result is None:
        raise NotFoundError("测试不存在")
    return result


@router.put("/{test_case_id}")
def update_test_case(test_case_id: int, body: TestCaseUpdateIn) -> dict:
    return run_service.update_test_case(test_case_id, **body.model_dump())


@router.get("/{test_case_id}/revisions")
def list_revisions(test_case_id: int) -> list[dict]:
    return run_service.list_test_case_revisions(test_case_id)


@router.post("/{test_case_id}/copy", status_code=201)
def copy_test_case(test_case_id: int) -> dict:
    return run_service.copy_test_case(test_case_id)


@router.post("/{test_case_id}/archive")
def archive_test_case(test_case_id: int) -> dict:
    return run_service.archive_test_case(test_case_id)


@router.post("/{test_case_id}/restore")
def restore_test_case(test_case_id: int) -> dict:
    return run_service.restore_test_case(test_case_id)
