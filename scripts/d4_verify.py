"""D4 验收脚本：后端四对象 API + 后台 run（线程 + 轮询 status）。

验收条件（docs/project2-final.md §6 D4）：
  POST /runs 创建 + GET /runs/{id} 返回 steps / 截图 / 结果。

流程：POST /projects → POST /test-cases → POST /runs → 轮询 GET /runs/{id}。

用法：
  python scripts/d4_verify.py [base_url]   # 默认 http://localhost:8010

前置：
  1) demo 站点已启动（uvicorn demo_site.server:app --port 8000）
  2) API 已启动（uvicorn backend.api:app --port 8010）
"""
import json
import sys
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8010"


def call(method: str, path: str, body: dict | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    print("== 1. 创建 Project ==")
    project = call("POST", "/projects", {"name": "D4 验收项目"})
    print("  project:", project)

    print("== 2. 创建 Test Case ==")
    tc = call("POST", "/test-cases", {
        "project_id": project["id"],
        "name": "登录 golden path（API 创建）",
        "start_url": "/login.html",
        "goal": "登录 demo 网站：输入邮箱和密码，点击 Sign in，进入 dashboard",
        "assertions": [
            {"kind": "url_contains", "target": "dashboard.html"},
            {"kind": "text_visible", "target": "Welcome"},
        ],
    })
    print(f"  test_case id={tc['id']} name={tc['name']}")

    print("== 3. POST /runs（后台线程执行）==")
    run = call("POST", "/runs", {"test_case_id": tc["id"]})
    run_id = run["id"]
    print(f"  run id={run_id} status={run['status']}")

    print("== 4. 轮询 GET /runs/{id} ==")
    detail = None
    for _ in range(60):  # 最多 60s
        time.sleep(1)
        detail = call("GET", f"/runs/{run_id}")
        if detail["status"] != "running":
            break
        print(f"  ...running（{_ + 1}s）", end="\r")

    print()
    print("== 5. Run 详情 ==")
    print(f"  status={detail['status']} duration={detail['duration']}s "
          f"metrics={detail['metrics']}")
    print(f"  fail_reason={detail['fail_reason']!r}")
    print(f"  screenshots={detail['screenshots']}")
    print(f"  assertions={detail['assertions']}")
    print("  执行轨迹：")
    for s in detail["steps"]:
        print(f"    {s['seq']}. [{s['status']}] {s['action']} id={s['element_id']} "
              f"text={s['text']} | {s['reason']}")

    ok = (
        detail["status"] == "passed"
        and len(detail["steps"]) >= 3
        and all(ok for _, _, ok in detail["assertions"])
    )
    print("== D4 验收 PASS ==" if ok else "== D4 验收 FAIL ==")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
