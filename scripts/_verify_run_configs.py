# -*- coding: utf-8 -*-
"""验证：批次逐用例配置覆盖。"""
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


# 批次：tc52 (click-test, timeout 600) + tc67 (click-button, timeout 600)
# 逐用例覆盖：52 -> timeout 180 / max_steps 12；67 不覆盖（用默认）
b = call("POST", "/batches", {
    "project_id": 11,
    "name": "__probe_cfg__",
    "description": "逐用例配置验证",
    "test_case_ids": [52, 67],
    "concurrency": 1,
    "run_configs": {"52": {"timeout": 180, "max_steps": 12}},
})
print("批次:", b["id"])

time.sleep(6)
d = call("GET", f"/batches/{b['id']}")
print("批次 run_configs:", d.get("run_configs"))
for r in d["runs"]:
    rd = call("GET", f"/runs/{r['id']}")
    snap = rd.get("tc_snapshot") or {}
    print(f"  run {r['id']} (tc {r['test_case_id']}): snapshot timeout={snap.get('timeout')} max_steps={snap.get('max_steps')}")
