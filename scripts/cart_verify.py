"""购物车 stretch 验收：products → cart → checkout → success 闭环。

用法：
  python scripts/cart_verify.py            # LLM 决策优先，失败回退购物车规则 stub
  python scripts/cart_verify.py --no-llm   # 纯规则

前置：demo 站点已启动（uvicorn demo_site.server:app --port 8000）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Assertion
from scripts.support.dev_rules import make_cart_rule, make_dev_decide
from backend.services.runtime import QARuntime


def main() -> int:
    use_llm = "--no-llm" not in sys.argv
    tc_path = ROOT / "test_cases" / "cart.json"
    tc = json.loads(tc_path.read_text(encoding="utf-8"))

    print(f"== Test Case：{tc['name']}（start_url={tc['start_url']}）==")
    assertions = [Assertion(**a) for a in tc["assertions"]]

    adapter = BrowserAdapter(headless=True)
    try:
        runtime = QARuntime(
            adapter=adapter,
            decide_fn=make_dev_decide(use_llm=use_llm, rule=make_cart_rule()),
            max_steps=tc["max_steps"],
            timeout_seconds=tc["timeout"],
        )
        state = runtime.run(goal=tc["goal"], assertions=assertions, start_url=tc["start_url"])

        print("== 执行轨迹 ==")
        for s in state.action_history:
            print(f"  {s.seq}. [{s.status}] {s.action} id={s.element_id} text={s.text} | {s.reason}")
        print("== 断言 ==")
        for asrt, ok in state.assertion_results:
            print(f"  {asrt.kind}:{asrt.target} = {ok}")
        print(f"== 结果：{state.test_status}（{state.fail_reason}）==")
        print(f"   steps={state.steps_taken} llm_calls={state.llm_calls} retries={state.retry_count} "
              f"elapsed={state.elapsed:.1f}s")

        if state.test_status == "passed":
            (ROOT / "screenshots").mkdir(exist_ok=True)
            adapter.screenshot(str(ROOT / "screenshots" / "d5_cart.png"))
            print("== 购物车 stretch PASS ==")
            return 0
        print("== 购物车 stretch FAIL ==")
        return 1
    finally:
        adapter.close()


if __name__ == "__main__":
    sys.exit(main())
