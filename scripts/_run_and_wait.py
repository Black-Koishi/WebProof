# -*- coding: utf-8 -*-
"""回归验证：触发指定 test case 并等待结果。"""
import json
import sys
import time
import urllib.request

def call(method, path, body=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("http://localhost:8010" + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())

ids = [int(x) for x in sys.argv[1:]]
for tid in ids:
    run = call("POST", "/runs", {"test_case_id": tid})
    d = None
    for _ in range(240):
        time.sleep(1)
        d = call("GET", "/runs/%d" % run["id"])
        if d["status"] != "running":
            break
    print("tc", tid, "->", d["status"], d.get("duration"))
