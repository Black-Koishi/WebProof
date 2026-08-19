"""D2 验收脚本：QA Runtime 循环跑通登录 golden path。

验收条件（docs/project2-final.md §6 D2）：
  登录 golden path 用 Python 脚本跑通（LLM 决策 + 确定性断言）

用法：
  python scripts/d2_verify.py            # LLM 不可用时回退规则 stub（无 .env 也能跑）
  python scripts/d2_verify.py --no-llm   # 强制规则 stub，不看 LLM

前置：demo 站点已启动（uvicorn demo_site.server:app --port 8000）。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.browser_adapter import BrowserAdapter
from backend.contracts import Action, Assertion
from backend.runtime import QARuntime


def make_login_rule():
    """规则 stub（登录专用）：email → password → signin → finish 阶段状态机。

    基于快照找元素（复用 d1 的匹配逻辑）；若页面已跳走（LLM 已代为完成某步），
    按 URL 判断直接 finish，保证回退路径也能跑通闭环。
    """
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
        # n >= 3：登录步骤已完成 → 确认进入 dashboard 后 finish
        if "dashboard" in snap.url:
            return Action(action="finish", reason="[规则]已进入 dashboard")
        return None

    return decide


def make_decide(use_llm: bool):
    """决策包装：LLM 优先（失败回退规则 stub），--no-llm 时纯规则。"""
    rule = make_login_rule()

    def decide(snap, goal, state):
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
    shots_dir = ROOT / "screenshots"
    shots_dir.mkdir(exist_ok=True)

    adapter = BrowserAdapter(headless=True)
    try:
        runtime = QARuntime(adapter=adapter, decide_fn=make_decide(use_llm))
        state = runtime.run(
            goal="登录 demo 网站：输入邮箱和密码，点击 Sign in，进入 dashboard",
            start_url="/login.html",
            assertions=[
                Assertion(kind="url_contains", target="dashboard.html"),
                Assertion(kind="text_visible", target="Welcome"),
            ],
        )

        print("== 执行轨迹 ==")
        for s in state.action_history:
            print(f"  {s.seq}. [{s.status}] {s.action} id={s.element_id} text={s.text} | {s.reason}")
        print("== 断言 ==")
        for asrt, ok in state.assertion_results:
            print(f"  {asrt.kind}:{asrt.target} = {ok}")
        print(f"== 结果：{state.test_status}（{state.fail_reason}）==")
        print(f"   steps={state.steps_taken} llm_calls={state.llm_calls} elapsed={state.elapsed:.1f}s")

        if state.test_status == "passed":
            adapter.screenshot(str(shots_dir / "d2_login.png"))
            print("== D2 闭环 PASS ==")
            return 0
        print("== D2 闭环 FAIL ==")
        return 1
    finally:
        adapter.close()


if __name__ == "__main__":
    sys.exit(main())
