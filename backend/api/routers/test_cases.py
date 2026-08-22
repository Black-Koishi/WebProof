"""测试用例 HTTP 接口：定义、版本、复制与归档。"""
from typing import Optional

from fastapi import APIRouter

from backend.application import catalog
from backend.api.schemas import TestCaseCreateIn, TestCaseUpdateIn
from backend.domain.errors import NotFoundError

router = APIRouter(prefix="/api/test-cases", tags=["test-cases"])

# ── 测试用例命令与查询 ──────────────────────────────

@router.post("", status_code=201)
def create_test_case(body: TestCaseCreateIn) -> dict:
    """在指定项目中创建测试用例及初始版本。

    Args:
        body: 已经通过接口模型校验的请求体。

    Returns:
        处理得到的结构化数据。
    """
    return catalog.create_test_case(**body.model_dump())


@router.get("")
def list_test_cases(project_id: Optional[int] = None, scope: str = "active") -> list[dict]:
    """按项目和归档范围查询测试用例。

    Args:
        project_id: 项目 ID。
        scope: 查询使用的归档范围。

    Returns:
        处理得到的结构化数据列表。
    """
    return catalog.list_test_cases(project_id=project_id, scope=scope)


@router.get("/{test_case_id}")
def get_test_case(test_case_id: int) -> dict:
    """返回单个测试用例的当前定义。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
    result = catalog.get_test_case(test_case_id)
    if result is None:
        raise NotFoundError("测试不存在")
    return result


@router.put("/{test_case_id}")
def update_test_case(test_case_id: int, body: TestCaseUpdateIn) -> dict:
    """更新测试用例并生成新的版本记录。

    Args:
        test_case_id: 测试用例 ID。
        body: 已经通过接口模型校验的请求体。

    Returns:
        处理得到的结构化数据。
    """
    return catalog.update_test_case(test_case_id, **body.model_dump())


@router.get("/{test_case_id}/revisions")
def list_revisions(test_case_id: int) -> list[dict]:
    """返回测试用例的不可变版本历史。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据列表。
    """
    return catalog.list_test_case_revisions(test_case_id)


@router.post("/{test_case_id}/copy", status_code=201)
def copy_test_case(test_case_id: int) -> dict:
    """复制现有测试定义为新的测试用例。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
    return catalog.copy_test_case(test_case_id)


@router.post("/{test_case_id}/archive")
def archive_test_case(test_case_id: int) -> dict:
    """归档没有活动执行的测试用例。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
    return catalog.archive_test_case(test_case_id)


@router.post("/{test_case_id}/restore")
def restore_test_case(test_case_id: int) -> dict:
    """恢复已归档测试用例。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据。
    """
    return catalog.restore_test_case(test_case_id)
