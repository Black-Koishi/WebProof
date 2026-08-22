"""项目与测试定义用例。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from backend.domain.errors import ConflictError, NotFoundError
from backend.persistence.sqlite import catalog_store

# ── 输入规范化 ──────────────────────────────────────

def _now() -> str:
    """返回数据库统一使用的本地时间字符串。

    Returns:
        处理得到的文本。
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _assertions(value) -> list[dict]:
    """校验并规范化产品允许的确定性校验类型。

    Args:
        value: 需要校验、转换或保存的值。

    Returns:
        处理得到的结构化数据列表。
    """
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


# ── 项目用例 ────────────────────────────────────────

def create_project(name: str, base_url: str = "http://localhost:8000",
                   description: str = "") -> dict:
    """创建项目，并返回其持久化结果。

    Args:
        name: 领域对象的显示名称。
        base_url: 项目对应的网站基础地址。
        description: 领域对象的补充说明。

    Returns:
        处理得到的结构化数据。
    """
    name = name.strip()
    if not name:
        raise ValueError("项目名称不能为空")
    project_id = catalog_store.create_project(
        name, description.strip(), base_url.strip(), _now(),
    )
    return get_project(project_id)


def get_project(project_id: int) -> Optional[dict]:
    """读取项目；不存在时返回 None。

    Args:
        project_id: 项目 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    return catalog_store.get_project(project_id)


def list_projects(scope: str = "active") -> list[dict]:
    """按 active、archived 或 all 范围列出项目。

    Args:
        scope: 查询使用的归档范围。

    Returns:
        处理得到的结构化数据列表。
    """
    if scope not in {"active", "archived", "all"}:
        raise ValueError("scope 必须为 active、archived 或 all")
    return catalog_store.list_projects(scope)


def update_project(project_id: int, name: str, base_url: str,
                   description: str = "") -> dict:
    """更新项目当前定义，历史运行快照不受影响。

    Args:
        project_id: 项目 ID。
        name: 领域对象的显示名称。
        base_url: 项目对应的网站基础地址。
        description: 领域对象的补充说明。

    Returns:
        处理得到的结构化数据。
    """
    if get_project(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    if not name.strip():
        raise ValueError("项目名称不能为空")
    catalog_store.update_project(
        project_id, name.strip(), description.strip(), base_url.strip(),
    )
    return get_project(project_id)


def archive_project(project_id: int) -> dict:
    """在没有活动运行时归档项目。

    Args:
        project_id: 项目 ID。

    Returns:
        处理得到的结构化数据。
    """
    if get_project(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    if catalog_store.has_active_runs(project_id):
        raise ConflictError("项目仍有正在等待或执行的运行任务")
    catalog_store.set_project_archived(project_id, _now())
    return get_project(project_id)


def restore_project(project_id: int) -> dict:
    """恢复已归档项目。

    Args:
        project_id: 项目 ID。

    Returns:
        处理得到的结构化数据。
    """
    if get_project(project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    catalog_store.set_project_archived(project_id, None)
    return get_project(project_id)


# ── 测试用例 ────────────────────────────────────────

def list_test_cases(project_id: Optional[int] = None, scope: str = "active") -> list[dict]:
    """按项目和归档范围列出测试用例。

    Args:
        project_id: 项目 ID。
        scope: 查询使用的归档范围。

    Returns:
        处理得到的结构化数据列表。
    """
    if scope not in {"active", "archived", "all"}:
        raise ValueError("scope 必须为 active、archived 或 all")
    return catalog_store.list_test_cases(project_id, scope)


def create_test_case(project_id: int, name: str, start_url: str, goal: str,
                     assertions: Optional[list[dict]] = None, max_steps: int = 25,
                     timeout: int = 120) -> dict:
    """创建测试用例并写入初始版本记录。

    Args:
        project_id: 项目 ID。
        name: 领域对象的显示名称。
        start_url: 测试用例的起始相对地址或完整地址。
        goal: 测试执行需要完成的目标。
        assertions: 测试结束后执行的确定性校验。
        max_steps: 允许执行的最大动作步数。
        timeout: 允许执行的最长时间，单位为秒。

    Returns:
        处理得到的结构化数据。
    """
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
    """读取测试用例及其所属项目信息。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    return catalog_store.get_test_case(test_case_id)


def update_test_case(test_case_id: int, name: str, start_url: str, goal: str,
                     assertions: Optional[list[dict]] = None, max_steps: int = 25,
                     timeout: int = 120) -> dict:
    """更新当前测试定义并追加一个不可变版本。

    Args:
        test_case_id: 测试用例 ID。
        name: 领域对象的显示名称。
        start_url: 测试用例的起始相对地址或完整地址。
        goal: 测试执行需要完成的目标。
        assertions: 测试结束后执行的确定性校验。
        max_steps: 允许执行的最大动作步数。
        timeout: 允许执行的最长时间，单位为秒。

    Returns:
        处理得到的结构化数据。
    """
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
    """复制活动测试用例，复用其当前配置。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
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
    """在没有活动执行时归档测试用例。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
    test_case = get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    if catalog_store.has_active_runs(test_case["project_id"], test_case_id):
        raise ConflictError("测试仍有正在等待或执行的运行任务")
    catalog_store.set_test_case_archived(test_case_id, _now())
    return get_test_case(test_case_id)


def restore_test_case(test_case_id: int) -> dict:
    """恢复测试用例；所属项目必须处于活动状态。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
    test_case = get_test_case(test_case_id)
    if test_case is None:
        raise NotFoundError(f"test_case {test_case_id} not found")
    if test_case.get("project_archived_at"):
        raise ConflictError("请先恢复所属项目")
    catalog_store.set_test_case_archived(test_case_id, None)
    return get_test_case(test_case_id)


def list_test_case_revisions(test_case_id: int) -> list[dict]:
    """列出测试用例的全部历史版本。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据列表。
    """
    return catalog_store.list_revisions(test_case_id)


def get_project_overview(project_id: int, test_scope: str = "active") -> Optional[dict]:
    """生成项目详情页需要的项目与测试聚合投影。

    Args:
        project_id: 项目 ID。
        test_scope: 测试用例的归档范围。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    if test_scope not in {"active", "archived"}:
        raise ValueError("test_scope 必须为 active 或 archived")
    return catalog_store.project_overview(project_id, test_scope)
