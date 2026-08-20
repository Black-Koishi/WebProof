# -*- coding: utf-8 -*-
"""清理批次验证产生的 probe 数据。"""
import sqlite3

conn = sqlite3.connect("web_test_agent.db")
cur = conn.cursor()
n_steps = cur.execute(
    "DELETE FROM run_steps WHERE run_id IN (SELECT id FROM runs WHERE batch_id IS NOT NULL)"
).rowcount
n_runs = cur.execute("DELETE FROM runs WHERE batch_id IS NOT NULL").rowcount
n_batches = cur.execute("DELETE FROM test_batches").rowcount
conn.commit()
print(f"清理: run_steps {n_steps}, runs {n_runs}, batches {n_batches}")
conn.close()
