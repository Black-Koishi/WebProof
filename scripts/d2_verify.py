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

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Assertion
from scripts.support.dev_rules import make_dev_decide
from backend.services.runtime import QARuntime


def main() -> int:
    use_llm = "--no-llm" not in sys.argv
    shots_dir = ROOT / "screenshots"
    shots_dir.mkdir(exist_ok=True)

    adapter = BrowserAdapter(headless=True)
    try:
        runtime = QARuntime(adapter=adapter, decide_fn=make_dev_decide(use_llm))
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
