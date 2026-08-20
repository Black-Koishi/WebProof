# -*- coding: utf-8 -*-
"""验证：通过率按 tc 终态 + start_url 留空可提交。"""
import json
import urllib.request

# 通过率：MiniWoB 项目
with urllib.request.urlopen("http://localhost:8010/projects/11", timeout=30) as r:
    ov = json.loads(r.read().decode())
n_tc = len(ov["test_cases"])
print(f"MiniWoB: tc={n_tc} runs_total={ov['runs_total']} runs_passed={ov['runs_passed']} "
      f"= {round(ov['runs_passed'] / ov['runs_total'] * 100, 1)}%")

# start_url 留空提交
req = urllib.request.Request(
    "http://localhost:8010/test-cases",
    data=json.dumps({"project_id": 11, "name": "__probe_empty_url__",
                     "start_url": "", "goal": "probe"}).encode(),
    headers={"Content-Type": "application/json"},
    method="POST",
)
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        tc = json.loads(r.read().decode())
    print(f"空 start_url 提交成功: id={tc['id']} start_url={tc['start_url']!r}")
except Exception as e:
    print("空 start_url 提交失败:", e)
