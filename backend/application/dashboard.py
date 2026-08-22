"""工作台统计用例。"""
from __future__ import annotations

from datetime import datetime, timedelta

from backend.persistence.sqlite import dashboard_queries

# ── 工作台查询用例 ──────────────────────────────────

def get_global_stats() -> dict:
    """返回不带时间窗口的基础对象数量。

    Returns:
        处理得到的结构化数据。
    """
    return dashboard_queries.global_stats()


def get_dashboard(period: str = "7d") -> dict:
    """把产品时间周期转换为截止时间并生成工作台投影。

    Args:
        period: 工作台统计时间周期。

    Returns:
        处理得到的结构化数据。
    """
    hours = {"24h": 24, "7d": 24 * 7, "30d": 24 * 30}
    if period not in hours:
        raise ValueError("period 必须为 24h、7d 或 30d")
    cutoff = (datetime.now() - timedelta(hours=hours[period])).strftime("%Y-%m-%d %H:%M:%S")
    return dashboard_queries.dashboard(period, cutoff)
