# -*- coding: utf-8 -*-
"""验证批次取消：创建含慢任务的批次 → 取消 → 确认中断。"""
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


# 慢任务：book-flight (56) + order-food (152)，并行 2
b = call("POST", "/batches", {
    "project_id": 11,
    "name": "__probe_cancel__",
    "description": "验证取消",
    "test_case_ids": [56, 152],
    "concurrency": 2,
})
print("创建批次:", b["id"])

time.sleep(6)  # 等 run 启动
d = call("GET", f"/batches/{b['id']}")
print("取消前:", d["status"], [(r["id"], r["status"]) for r in d["runs"]])

r = call("POST", f"/batches/{b['id']}/cancel")
print("取消响应:", r)

time.sleep(5)
d = call("GET", f"/batches/{b['id']}")
print("取消后批次:", d["status"])
print("取消后 runs:", [(x["id"], x["status"], (x["fail_reason"] or "")[:40]) for x in d["runs"]])
