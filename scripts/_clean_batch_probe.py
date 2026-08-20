# -*- coding: utf-8 -*-
"""清理批次验证产生的 probe 数据（只删 __probe 开头的，绝不动用户数据）。"""
import sqlite3

conn = sqlite3.connect("web_test_agent.db")
cur = conn.cursor()

# 找出 probe 批次（name 以 __probe 开头）
probe_ids = [r[0] for r in cur.execute(
    "SELECT id FROM test_batches WHERE name LIKE '__probe%'"
).fetchall()]
print("probe 批次:", probe_ids)

if probe_ids:
    placeholders = ",".join("?" * len(probe_ids))
    n_steps = cur.execute(
        f"DELETE FROM run_steps WHERE run_id IN (SELECT id FROM runs WHERE batch_id IN ({placeholders}))",
        probe_ids,
    ).rowcount
    n_runs = cur.execute(
        f"DELETE FROM runs WHERE batch_id IN ({placeholders})", probe_ids
    ).rowcount
    n_batches = cur.execute(
        f"DELETE FROM test_batches WHERE id IN ({placeholders})", probe_ids
    ).rowcount
    conn.commit()
    print(f"清理: run_steps {n_steps}, runs {n_runs}, batches {n_batches}")

left = cur.execute("SELECT COUNT(*) FROM test_batches").fetchone()[0]
print("剩余批次:", left)
conn.close()
