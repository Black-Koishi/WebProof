# -*- coding: utf-8 -*-
"""重跑 MiniWoB 所有未通过（failed/review）的任务，汇总结果。"""
import json
import sqlite3
import time
import urllib.request
from collections import Counter

API = "http://localhost:8010"


def call(method, path, body=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def get_failed_tc():
    conn = sqlite3.connect("web_test_agent.db")
    rows = conn.execute(
        """
        SELECT tc.id, tc.start_url, r.status
        FROM test_cases tc
        JOIN projects p ON p.id = tc.project_id
        JOIN runs r ON r.id = (SELECT MAX(id) FROM runs WHERE test_case_id = tc.id)
        WHERE p.name LIKE '%MiniWoB%' AND r.status != 'passed'
        ORDER BY tc.id
        """
    ).fetchall()
    conn.close()
    return rows  # [(id, start_url, old_status)]


def main():
    targets = get_failed_tc()
    if not targets:
        print("没有未通过的任务")
        return
    print(f"重跑 {len(targets)} 个未通过任务…")
    t_start = time.time()
    results = []
    for i, (tc_id, start_url, old_status) in enumerate(targets):
        try:
            run = call("POST", "/runs", {"test_case_id": tc_id})
            d = None
            for _ in range(720):  # timeout 600s + 余量
                time.sleep(1)
                d = call("GET", "/runs/%d" % run["id"])
                if d["status"] != "running":
                    break
            status = d["status"]
            duration = d["duration"]
        except Exception:
            status = "error"
            duration = None
        results.append((tc_id, start_url, old_status, status, duration))
        done = i + 1
        if done % 10 == 0 or done == len(targets):
            passed = sum(1 for r in results if r[3] == "passed")
            print(f"[{done}/{len(targets)}] 已跑 {done} | 本次转 PASS {passed} | "
                  f"耗时 {time.time() - t_start:.0f}s | 最近: {start_url}={status}")

    c = Counter(r[3] for r in results)
    print("\n===== 重跑汇总 =====")
    for s, n in sorted(c.items()):
        print(f"  {s}: {n}")
    print("\n仍非 passed 明细:")
    for tc_id, start_url, old, status, dur in results:
        if status != "passed":
            d = f"{dur:.0f}s" if dur else "?"
            print(f"  {tc_id:>3} {start_url:<38} {old}->{status} ({d})")
    with open("scripts/_miniwob_rerun_results.json", "w", encoding="utf-8") as f:
        json.dump([[a, b, c, d, e] for a, b, c, d, e in results], f, ensure_ascii=False, indent=1)
    print("\n结果已存 scripts/_miniwob_rerun_results.json")


if __name__ == "__main__":
    main()
