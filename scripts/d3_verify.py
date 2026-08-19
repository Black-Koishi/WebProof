"""D3 验收脚本：失败恢复 + 从 test_case 读取配置跑登录 golden path。

验收条件（docs/project2-final.md §6 D3）：
  登录 golden path 必须 PASS；从 test_case 读取 start_url/goal/assertions。
  失败恢复：执行失败 → 重新 observe → 重新决策（re-plan），单步 ≤3 次；
  仍失败 → 保存现场（截图/错误）→ FAIL。

用法：
  python scripts/d3_verify.py                # LLM 决策优先，失败回退规则 stub
  python scripts/d3_verify.py --no-llm       # 强制规则 stub
  python scripts/d3_verify.py --fault        # 故障注入：首次决策故意选不存在的元素，
                                             #   验证「元素缺失 → 重新观察 + re-plan」恢复

前置：demo 站点已启动（uvicorn demo_site.server:app --port 8000）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.browser_adapter import BrowserAdapter
from backend.contracts import Action, Assertion
from backend.runtime import QARuntime


def load_test_case(name: str) -> dict:
    """从 test_cases/{name}.json 读取 Test Case（D4 起改为从 SQLite 读取）。"""
    path = ROOT / "test_cases" / f"{name}.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def make_login_rule():
    """规则 stub（登录专用）：email → password → signin → finish 阶段状态机。"""
    phase = {"n": 0}

    def find(snap, text_part):
        for el in snap.elements:
            haystack = f"{el.text} {el.placeholder}".lower()
            if text_part.lower() in haystack:
                return el.index
        return None

    def decide(snap, goal, state):
        n = phase["n"]
        if n == 0:
            idx = find(snap, "email") or find(snap, "Enter your email")
            if idx is None:
                return None
            phase["n"] = 1
            return Action(action="input", element_id=idx, text="test@test.com", reason="[规则]输入邮箱")
        if n == 1:
            idx = find(snap, "password") or find(snap, "Enter your password")
            if idx is None:
                return None
            phase["n"] = 2
            return Action(action="input", element_id=idx, text="secret123", reason="[规则]输入密码")
        if n == 2:
            idx = find(snap, "Sign in")
            if idx is None:
                return None
            phase["n"] = 3
            return Action(action="click", element_id=idx, reason="[规则]点击登录")
        if "dashboard" in snap.url:
            return Action(action="finish", reason="[规则]已进入 dashboard")
        return None

    return decide


def make_decide(use_llm: bool, fault_inject: bool):
    """决策包装：LLM 优先（失败回退规则 stub）；--fault 时首次决策注入不存在的元素。"""
    rule = make_login_rule()
    faulted = {"done": False}

    def decide(snap, goal, state):
        # 故障注入：把第一次决策替换为「点击不存在的元素 999」，
        # 验证执行失败后 runtime 重新观察 + re-plan 能恢复（对 LLM/规则路径均生效）
        if fault_inject and not faulted["done"]:
            faulted["done"] = True
            return Action(action="click", element_id=999, reason="[故障注入]故意选不存在的元素")
        if use_llm:
            from backend.llm import decide as llm_decide
            state.llm_calls += 1
            act = llm_decide(snap, goal, history=state.action_history)
            if act is not None:
                return act
        return rule(snap, goal, state)

    return decide


def main() -> int:
    use_llm = "--no-llm" not in sys.argv
    fault_inject = "--fault" in sys.argv
    shots_dir = ROOT / "screenshots"
    shots_dir.mkdir(exist_ok=True)

    tc = load_test_case("login")
    print(f"== Test Case：{tc['name']}（start_url={tc['start_url']}）==")
    assertions = [Assertion(**a) for a in tc["assertions"]]

    adapter = BrowserAdapter(headless=True)
    try:
        runtime = QARuntime(
            adapter=adapter,
            decide_fn=make_decide(use_llm, fault_inject),
            max_steps=tc["max_steps"],
            timeout_seconds=tc["timeout"],
        )
        state = runtime.run(
            goal=tc["goal"],
            assertions=assertions,
            start_url=tc["start_url"],
        )

        print("== 执行轨迹 ==")
        for s in state.action_history:
            print(f"  {s.seq}. [{s.status}] {s.action} id={s.element_id} text={s.text} | {s.reason}")
        print("== 断言 ==")
        for asrt, ok in state.assertion_results:
            print(f"  {asrt.kind}:{asrt.target} = {ok}")
        print(f"== 结果：{state.test_status}（{state.fail_reason}）==")
        print(f"   steps={state.steps_taken} llm_calls={state.llm_calls} retries={state.retry_count} "
              f"elapsed={state.elapsed:.1f}s screenshots={state.screenshots}")

        if state.test_status == "passed":
            adapter.screenshot(str(shots_dir / "d3_login.png"))
            print("== D3 闭环 PASS ==")
            return 0
        print("== D3 闭环 FAIL ==")
        return 1
    finally:
        adapter.close()


if __name__ == "__main__":
    sys.exit(main())
