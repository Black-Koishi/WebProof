from fastapi import APIRouter

from backend.api.schemas import ProjectIn
from backend.domain.errors import NotFoundError
from backend.services import run_service

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.post("", status_code=201)
def create_project(body: ProjectIn) -> dict:
    return run_service.create_project(**body.model_dump())


@router.get("")
def list_projects(scope: str = "active") -> list[dict]:
    return run_service.list_projects(scope)


@router.get("/{project_id}")
def get_project(project_id: int, test_scope: str = "active") -> dict:
    result = run_service.get_project_overview(project_id, test_scope)
    if result is None:
        raise NotFoundError("项目不存在")
    return result


@router.put("/{project_id}")
def update_project(project_id: int, body: ProjectIn) -> dict:
    return run_service.update_project(project_id, **body.model_dump())


@router.post("/{project_id}/archive")
def archive_project(project_id: int) -> dict:
    return run_service.archive_project(project_id)


@router.post("/{project_id}/restore")
def restore_project(project_id: int) -> dict:
    return run_service.restore_project(project_id)
