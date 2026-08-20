"""MiniWoB 批量运行：串行执行全部任务并汇总结果。

用法：
  python scripts/_miniwob_run_all.py [--limit N] [--start-from TC_ID]
    --limit N       只跑前 N 个
    --start-from ID 从 test_case id >= ID 开始跑（断点续跑，跳过已完成的）
"""
import json
import sys
import time
import urllib.request

API = "http://localhost:8010"
LIMIT = None
START_FROM = None
if "--limit" in sys.argv:
    LIMIT = int(sys.argv[sys.argv.index("--limit") + 1])
if "--start-from" in sys.argv:
    START_FROM = int(sys.argv[sys.argv.index("--start-from") + 1])


def call(method, path, body=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def main():
    tcs = call("GET", "/test-cases")
    miniwob = [tc for tc in tcs if tc["start_url"].startswith("/miniwob/")]
    miniwob.sort(key=lambda t: t["id"])
    if START_FROM is not None:
        miniwob = [t for t in miniwob if t["id"] >= START_FROM]
    if LIMIT:
        miniwob = miniwob[:LIMIT]

    results = []
    print(f"共 {len(miniwob)} 个 MiniWoB 任务，开始串行执行…")
    t_start = time.time()
    for i, tc in enumerate(miniwob):
        try:
            run = call("POST", "/runs", {"test_case_id": tc["id"]})
            d = None
            for _ in range(720):  # timeout 600s + 余量：轮询足够长，避免误判 running
                time.sleep(1)
                d = call("GET", f"/runs/{run['id']}")
                if d["status"] != "running":
                    break
            status = d["status"]
            duration = d["duration"]
        except Exception as e:
            status = "error"
            duration = None
        results.append((tc["name"], status, duration))
        done = i + 1
        if done % 10 == 0 or done == len(miniwob):
            passed = sum(1 for _, s, _ in results if s == "passed")
            print(f"[{done}/{len(miniwob)}] 已跑 {done} 个 | 累计 PASS {passed} | "
                  f"耗时 {time.time() - t_start:.0f}s | 最近: {tc['name']}={status}")

    print("\n===== 汇总 =====")
    from collections import Counter
    counter = Counter(s for _, s, _ in results)
    for s, n in sorted(counter.items()):
        print(f"  {s}: {n}")
    print("\n非 passed 明细:")
    for name, status, dur in results:
        if status != "passed":
            print(f"  {name}: {status}" + (f" ({dur}s)" if dur else ""))
    with open("scripts/_miniwob_results.json", "w", encoding="utf-8") as f:
        json.dump([[n, s, d] for n, s, d in results], f, ensure_ascii=False, indent=1)
    print("\n结果已存 scripts/_miniwob_results.json")


if __name__ == "__main__":
    main()
