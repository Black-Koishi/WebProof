# -*- coding: utf-8 -*-
"""验证：重跑 TodoMVC 测试，观察最终判断是否不再因证据不完整而 REVIEW。"""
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


# 找 TodoMVC 用例
tcs = call("GET", "/api/test-cases")
todo = [t for t in tcs if "TodoMVC" in t["name"]]
if not todo:
    print("未找到 TodoMVC 用例")
    raise SystemExit(1)
tc = todo[0]
print("用例:", tc["id"], tc["name"])

# 重跑
run = call("POST", "/api/runs", {"test_case_id": tc["id"]})
print("run:", run["id"], run.get("task_ref"))

# 轮询到完成（最多 5 分钟）
for i in range(150):
    time.sleep(2)
    d = call("GET", f"/api/runs/{run['id']}")
    if d["status"] not in ("queued", "running"):
        break
print(f"最终: status={d['status']} failure_code={d.get('failure_code')} phase={d.get('phase')}")
print(f"fail_reason={(d.get('fail_reason') or '')[:200]}")
judgment = d.get("judgment") or {}
print(f"semantic: {json.dumps(judgment.get('semantic'), ensure_ascii=False)[:300]}")
print(f"facts 数: {len(judgment.get('facts', []))}")
for f in judgment.get("facts", [])[:10]:
    print(f"  {f.get('fact_id')} {f.get('source_type')} {f.get('value','')[:50]!r}")
print(f"review_reason: {json.dumps(judgment.get('review_reason'), ensure_ascii=False)[:300]}")
