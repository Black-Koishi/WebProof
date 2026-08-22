"""人工复核用例。"""
from __future__ import annotations

from datetime import datetime

from backend.persistence.sqlite import run_queries, run_store


def review_run(run_id: int, verdict: str, note: str = "") -> dict:
    reviewed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    run_store.review_run(run_id, verdict=verdict, note=note, reviewed_at=reviewed_at)
    return run_queries.get_run(run_id)
