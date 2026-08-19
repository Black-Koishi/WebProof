"""D5 完整演示：通过 API 走一遍「创建 test case → 发起 run → 轮询结果」，
前端 Run Detail 页可实时查看（截图轮询 2s）。

用法：
  python scripts/d5_demo.py [base_url]    # 默认 http://localhost:8010

前置：demo 站(8000) + API(8010) + 前端 dev(5173) 已启动。
"""
import json
import sys
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8010"


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    print("== D5 完整演示（API 全流程）==")
    projects = call("GET", "/projects")
    pid = projects[0]["id"] if projects else call("POST", "/projects", {"name": "演示项目"})["id"]

    tc = call("POST", "/test-cases", {
        "project_id": pid,
        "name": "购物车下单（D5 演示）",
        "start_url": "/products.html",
        "goal": "加一个商品到购物车，结算并完成下单，进入订单成功页",
        "assertions": [
            {"kind": "url_contains", "target": "success.html"},
            {"kind": "text_visible", "target": "Order created successfully"},
        ],
    })
    print(f"1. test_case #{tc['id']}：{tc['name']}（{tc['start_url']}）")

    run = call("POST", "/runs", {"test_case_id": tc["id"]})
    print(f"2. POST /runs → run #{run['id']} status={run['status']}（后台线程执行）")

    detail = None
    for _ in range(60):
        time.sleep(1)
        detail = call("GET", f"/runs/{run['id']}")
        if detail["status"] != "running":
            break

    print(f"3. run #{detail['id']}：{detail['status']} "
          f"duration={detail['duration']}s metrics={detail['metrics']}")
    print(f"   screenshots={detail['screenshots']}")
    print(f"   assertions={detail['assertions']}")
    print("   执行轨迹：")
    for s in detail["steps"]:
        print(f"     {s['seq']}. [{s['status']}] {s['action']} id={s['element_id']} | {s['reason']}")

    ok = detail["status"] == "passed" and all(ok for _, _, ok in detail["assertions"])
    print(f"4. 前端查看：http://localhost:5173（Run #{detail['id']} 详情页展示轨迹 + 截图轮询）")
    print("== D5 完整演示 PASS ==" if ok else "== D5 完整演示 FAIL ==")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
