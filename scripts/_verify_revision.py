# -*- coding: utf-8 -*-
"""验证：编辑测试用例 → 自动 revision → run 快照。"""
import json
import urllib.request

API = "http://localhost:8010"


def call(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


# 1. 用 click-test (52) 验证：当前 revision
tc = call("GET", "/test-cases/52")
print(f"tc52 当前: name={tc['name'][:20]} revision={tc.get('revision')} timeout={tc['timeout']}")

# 2. 编辑（timeout 改 300）→ revision+1
upd = call("PUT", "/test-cases/52", {
    "project_id": 11, "name": tc["name"], "start_url": tc["start_url"],
    "goal": tc["goal"], "assertions": tc.get("assertions", []),
    "max_steps": tc["max_steps"], "timeout": 300,
})
print(f"编辑后: revision={upd['revision']} timeout={upd['timeout']}")

# 3. 版本历史
revs = call("GET", "/test-cases/52/revisions")
print("版本历史:", [(r["revision"], r["timeout"]) for r in revs])

# 4. 跑一个 run → 快照应有 revision + timeout 300
run = call("POST", "/runs", {"test_case_id": 52})
import time
time.sleep(8)
d = call("GET", f"/runs/{run['id']}")
snap = d.get("tc_snapshot")
print(f"run {run['id']} 快照: {snap}")

# 5. 改回原 timeout（还原现场）
call("PUT", "/test-cases/52", {
    "project_id": 11, "name": tc["name"], "start_url": tc["start_url"],
    "goal": tc["goal"], "assertions": tc.get("assertions", []),
    "max_steps": tc["max_steps"], "timeout": tc["timeout"],
})
print("已还原 timeout:", tc["timeout"])
