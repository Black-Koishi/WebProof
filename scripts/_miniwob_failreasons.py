# -*- coding: utf-8 -*-
"""看非 passed 任务的 fail_reason，分类失败原因。"""
import sqlite3

conn = sqlite3.connect("web_test_agent.db")
conn.row_factory = sqlite3.Row
rows = conn.execute(
    """
    SELECT tc.id, tc.start_url, r.status, r.fail_reason
    FROM test_cases tc
    JOIN projects p ON p.id = tc.project_id
    JOIN runs r ON r.id = (SELECT MAX(id) FROM runs WHERE test_case_id = tc.id)
    WHERE p.name LIKE '%MiniWoB%' AND r.status != 'passed'
    ORDER BY tc.id
    """
).fetchall()
for r in rows:
    reason = (r["fail_reason"] or "")[:90]
    print(f"{r['id']:>3} {r['start_url']:<36} {r['status']:<7} | {reason}")
conn.close()
