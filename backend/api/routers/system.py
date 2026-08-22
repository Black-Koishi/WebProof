"""系统 HTTP 接口：健康检查、资源容量、统计和工作台。"""
from fastapi import APIRouter

from backend.application import dashboard
from backend.application.system_capacity import get_system_capacity

router = APIRouter(prefix="/api", tags=["system"])

# ── 系统状态与工作台 ────────────────────────────────

@router.get("/health")
def health() -> dict:
    """提供无依赖的服务存活检查。

    Returns:
        处理得到的结构化数据。
    """
    return {"status": "ok"}


@router.get("/system/capacity")
def system_capacity() -> dict:
    """返回当前执行并发能力和资源摘要。

    Returns:
        处理得到的结构化数据。
    """
    return get_system_capacity()


@router.get("/stats")
def get_stats() -> dict:
    """返回全局项目、测试和运行数量。

    Returns:
        处理得到的结构化数据。
    """
    return dashboard.get_global_stats()


@router.get("/dashboard")
def get_dashboard(period: str = "7d") -> dict:
    """返回指定统计周期的工作台投影。

    Args:
        period: 工作台统计时间周期。

    Returns:
        处理得到的结构化数据。
    """
    return dashboard.get_dashboard(period)
