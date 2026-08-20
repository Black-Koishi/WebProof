# -*- coding: utf-8 -*-
"""汇总 MiniWoB 全量 130 个 tc 的最近一次 run 结果。"""
import sqlite3
from collections import Counter

conn = sqlite3.connect("web_test_agent.db")
conn.row_factory = sqlite3.Row
rows = conn.execute(
    """
    SELECT tc.id, tc.name, tc.start_url, r.status, r.duration
    FROM test_cases tc
    JOIN projects p ON p.id = tc.project_id
    JOIN runs r ON r.id = (SELECT MAX(id) FROM runs WHERE test_case_id = tc.id)
    WHERE p.name LIKE '%MiniWoB%'
    ORDER BY tc.id
    """
).fetchall()

c = Counter(r["status"] for r in rows)
print("全量分布:", dict(c), "| 总 tc:", len(rows))
print()
print("=== 非 passed 明细 ===")
for r in rows:
    if r["status"] != "passed":
        d = f"{r['duration']:.0f}s" if r["duration"] is not None else "?"
        print(f"  {r['id']:>3} {r['start_url']:<38} {r['status']:<8} {d}")
conn.close()
