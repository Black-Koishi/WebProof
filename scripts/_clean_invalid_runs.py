# -*- coding: utf-8 -*-
"""清理 started_at 或 duration 为 NULL 的无效 run 及其 run_steps。"""
import sqlite3

conn = sqlite3.connect("web_test_agent.db")
cur = conn.cursor()

# 找出无效 run
ids = [r[0] for r in cur.execute(
    "SELECT id FROM runs WHERE started_at IS NULL OR duration IS NULL"
).fetchall()]
print("无效 run ids:", ids)

if ids:
    placeholders = ",".join("?" * len(ids))
    # 1. 删除关联的 run_steps（SQLite 默认不强制外键，需手动清孤儿）
    n_steps = cur.execute(
        f"DELETE FROM run_steps WHERE run_id IN ({placeholders})", ids
    ).rowcount
    # 2. 删除 runs
    n_runs = cur.execute(
        f"DELETE FROM runs WHERE id IN ({placeholders})", ids
    ).rowcount
    conn.commit()
    print(f"已删除 run_steps: {n_steps} 行, runs: {n_runs} 行")

# 验证：残留 NULL 数
left = cur.execute(
    "SELECT COUNT(*) FROM runs WHERE started_at IS NULL OR duration IS NULL"
).fetchone()[0]
print("剩余无效 run:", left)
conn.close()
