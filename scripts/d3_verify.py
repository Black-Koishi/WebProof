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

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Assertion
from scripts.support.dev_rules import make_dev_decide
from backend.services.runtime import QARuntime


def load_test_case(name: str) -> dict:
    """从 test_cases/{name}.json 读取 Test Case（D4 起改为从 SQLite 读取）。"""
    path = ROOT / "test_cases" / f"{name}.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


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
            decide_fn=make_dev_decide(use_llm, fault_inject),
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
