# -*- coding: utf-8 -*-
"""验证批次全流程：创建（并行2）→ 详情 → 状态聚合。"""
import json
import time
import urllib.request

API = "http://localhost:8010"


def call(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


# 健康检查
print("health:", call("GET", "/health"))

# 创建批次：选 3 个 MiniWoB 简单任务（click-test 52, click-button 67, login-user 145），并行度 2
b = call("POST", "/batches", {
    "project_id": 11,
    "name": "__probe_batch__",
    "description": "验证批次并行调度",
    "test_case_ids": [52, 67, 145],
    "concurrency": 2,
})
print("创建批次:", b["id"], b["status"])

# 轮询批次详情（最多 120s）
for i in range(60):
    time.sleep(2)
    d = call("GET", f"/batches/{b['id']}")
    statuses = [(r["id"], r["status"], r["test_case_name"]) for r in d["runs"]]
    n_running = sum(1 for r in d["runs"] if r["status"] == "running")
    print(f"  t={i*2}s 批次={d['status']} 并发中={n_running} runs={statuses}")
    if d["status"] != "running":
        break

print("最终状态:", d["status"], "| finished_at:", d.get("finished_at"))
