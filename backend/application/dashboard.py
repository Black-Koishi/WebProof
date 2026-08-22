"""工作台统计用例。"""
from __future__ import annotations

from datetime import datetime, timedelta

from backend.persistence.sqlite import dashboard_queries


def get_global_stats() -> dict:
    return dashboard_queries.global_stats()


def get_dashboard(period: str = "7d") -> dict:
    hours = {"24h": 24, "7d": 24 * 7, "30d": 24 * 30}
    if period not in hours:
        raise ValueError("period 必须为 24h、7d 或 30d")
    cutoff = (datetime.now() - timedelta(hours=hours[period])).strftime("%Y-%m-%d %H:%M:%S")
    return dashboard_queries.dashboard(period, cutoff)
