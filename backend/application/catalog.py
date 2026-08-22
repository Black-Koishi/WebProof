"""项目与测试定义用例。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from backend.domain.errors import ConflictError, NotFoundError
from backend.persistence.sqlite import catalog_store


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _assertions(value) -> list[dict]:
    items = value if isinstance(value, list) else []
    allowed = {"url_contains", "text_visible", "element_visible"}
    result = []
    for item in items:
        kind = str(item.get("kind", ""))
        target = str(item.get("target", "")).strip()
        if kind not in allowed:
            raise ValueError(f"不支持的确定性校验类型: {kind}")
        if not target:
            raise ValueError("确定性校验的值不能为空")
        result.append({"kind": kind, "target": target})
    return result


def create_project(name: str, base_url: str = "http://localhost:8000",
                   description: str = "") -> dict:
    name = name.strip()
    if not name:
        raise ValueError("项目名称不能为空")
    project_id = catalog_store.create_project(
        name, description.strip(), base_url.strip(), _now(),
    )
    return get_project(project_id)


def get_project(project_id: int) -> Optional[dict]:
    return catalog_store.get_project(project_id)


def list_projects(scope: str = "active") -> list[dict]:
    if scope not in {"active", "archived", "all"}:
        raise ValueError("scope 必须为 active、archived 或 all")
    return catalog_store.list_projects(scope)


def update_project(project_id: int, name: str, base_url: str,
                   description: str = "") -> dict:
    if get_project(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    if not name.strip():
        raise ValueError("项目名称不能为空")
    catalog_store.update_project(
        project_id, name.strip(), description.strip(), base_url.strip(),
    )
    return get_project(project_id)


def archive_project(project_id: int) -> dict:
    if get_project(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    if catalog_store.has_active_runs(project_id):
        raise ConflictError("项目仍有正在等待或执行的运行任务")
    catalog_store.set_project_archived(project_id, _now())
    return get_project(project_id)


def restore_project(project_id: int) -> dict:
    if get_project(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    catalog_store.set_project_archived(project_id, None)
    return get_project(project_id)


def list_test_cases(project_id: Optional[int] = None, scope: str = "active") -> list[dict]:
    if scope not in {"active", "archived", "all"}:
        raise ValueError("scope 必须为 active、archived 或 all")
    return catalog_store.list_test_cases(project_id, scope)


def create_test_case(project_id: int, name: str, start_url: str, goal: str,
                     assertions: Optional[list[dict]] = None, max_steps: int = 25,
                     timeout: int = 120) -> dict:
    project = get_project(project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    if project.get("archived_at"):
        raise ConflictError("已归档项目不能创建测试")
    record = {
        "project_id": project_id, "name": name.strip(), "start_url": start_url.strip(),
        "goal": goal.strip(), "assertions": _assertions(assertions or []),
        "max_steps": max_steps, "timeout": timeout,
    }
    return get_test_case(catalog_store.create_test_case(record, _now()))


def get_test_case(test_case_id: int) -> Optional[dict]:
    return catalog_store.get_test_case(test_case_id)


def update_test_case(test_case_id: int, name: str, start_url: str, goal: str,
                     assertions: Optional[list[dict]] = None, max_steps: int = 25,
                     timeout: int = 120) -> dict:
    test_case = get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    if test_case.get("archived_at"):
        raise ConflictError("已归档测试不能编辑")
    catalog_store.update_test_case(test_case_id, {
        "name": name.strip(), "start_url": start_url.strip(), "goal": goal.strip(),
        "assertions": _assertions(assertions or []), "max_steps": max_steps,
        "timeout": timeout,
    }, _now())
    return get_test_case(test_case_id)


def copy_test_case(test_case_id: int) -> dict:
    test_case = get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    if test_case.get("archived_at") or test_case.get("project_archived_at"):
        raise ConflictError("请先恢复项目和测试后再复制")
    return create_test_case(
        test_case["project_id"], f"{test_case['name']}（副本）", test_case["start_url"],
        test_case["goal"], test_case["assertions"], test_case["max_steps"], test_case["timeout"],
    )


def archive_test_case(test_case_id: int) -> dict:
    test_case = get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    if catalog_store.has_active_runs(test_case["project_id"], test_case_id):
        raise ConflictError("测试仍有正在等待或执行的运行任务")
    catalog_store.set_test_case_archived(test_case_id, _now())
    return get_test_case(test_case_id)


def restore_test_case(test_case_id: int) -> dict:
    test_case = get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    if test_case.get("project_archived_at"):
        raise ConflictError("请先恢复所属项目")
    catalog_store.set_test_case_archived(test_case_id, None)
    return get_test_case(test_case_id)


def list_test_case_revisions(test_case_id: int) -> list[dict]:
    return catalog_store.list_revisions(test_case_id)


def get_project_overview(project_id: int, test_scope: str = "active") -> Optional[dict]:
    if test_scope not in {"active", "archived"}:
        raise ValueError("test_scope 必须为 active 或 archived")
    return catalog_store.project_overview(project_id, test_scope)
