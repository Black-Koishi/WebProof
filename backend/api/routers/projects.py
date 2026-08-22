"""项目 HTTP 接口：列表、详情、编辑及归档生命周期。"""
from fastapi import APIRouter

from backend.application import catalog
from backend.api.schemas import ProjectIn
from backend.domain.errors import NotFoundError

router = APIRouter(prefix="/api/projects", tags=["projects"])

# ── 项目命令与查询 ──────────────────────────────────

@router.post("", status_code=201)
def create_project(body: ProjectIn) -> dict:
    """创建一个新的被测项目。"""
    return catalog.create_project(**body.model_dump())


@router.get("")
def list_projects(scope: str = "active") -> list[dict]:
    """按归档范围返回项目列表及摘要。"""
    return catalog.list_projects(scope)


@router.get("/{project_id}")
def get_project(project_id: int, test_scope: str = "active") -> dict:
    """返回项目详情及其测试用例概览。"""
    result = catalog.get_project_overview(project_id, test_scope)
    if result is None:
        raise NotFoundError("项目不存在")
    return result


@router.put("/{project_id}")
def update_project(project_id: int, body: ProjectIn) -> dict:
    """更新项目名称、说明和基础地址。"""
    return catalog.update_project(project_id, **body.model_dump())


@router.post("/{project_id}/archive")
def archive_project(project_id: int) -> dict:
    """归档没有活动运行任务的项目。"""
    return catalog.archive_project(project_id)


@router.post("/{project_id}/restore")
def restore_project(project_id: int) -> dict:
    """恢复已归档项目。"""
    return catalog.restore_project(project_id)
