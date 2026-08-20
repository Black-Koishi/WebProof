"""D1 验收脚本：验证「observe → 决策 → 执行 → 重新 observe」闭环。

前置：
  1) pip install -r requirements.txt && playwright install chromium
  2) 启动 demo 站点：uvicorn demo_site.server:app --port 8000

用法：
  python scripts/d1_verify.py            # 规则 stub 决策（不依赖网络，先跑这个）
  python scripts/d1_verify.py --llm      # DeepSeek 决策（需 .env 配好 LLM_API_KEY）
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Action


def rule_decide(snapshot, step):
    """规则 stub：按元素文本/占位符匹配目标元素，保证闭环不依赖 LLM。"""

    def find(text_part):
        for el in snapshot.elements:
            haystack = f"{el.text} {el.placeholder}".lower()
            if text_part.lower() in haystack:
                return el.index
        return None

    if step == "email":
        idx = find("email") or find("Enter your email")
        return Action(action="input", element_id=idx, text="test@test.com", reason="输入邮箱")
    if step == "password":
        idx = find("password") or find("Enter your password")
        return Action(action="input", element_id=idx, text="secret123", reason="输入密码")
    if step == "signin":
        idx = find("Sign in")
        return Action(action="click", element_id=idx, reason="点击登录")
    return None


def main() -> int:
    use_llm = "--llm" in sys.argv
    shots_dir = ROOT / "screenshots"
    shots_dir.mkdir(exist_ok=True)

    adapter = BrowserAdapter(headless=True)
    try:
        print("== 1. 打开登录页 ==")
        adapter.navigate("/login.html")

        for step in ("email", "password", "signin"):
            snap = adapter.observe()
            print(f"-- observe（{snap.url}）：{len(snap.elements)} 个元素")

            if use_llm:
                from backend.reasoning.llm import decide as llm_decide
                act = llm_decide(snap, "登录 demo 网站")
                if act is None:
                    act = rule_decide(snap, step)
            else:
                act = rule_decide(snap, step)

            if act is None:
                print(f"!! {step}：找不到目标元素 → FAIL")
                return 1
            print(f"-- decide：{act.model_dump_json()}")

            if act.action == "input":
                adapter.input(act.element_id, act.text)
            elif act.action == "click":
                adapter.click(act.element_id)

        ok_url = adapter.assert_url_contains("dashboard.html")
        ok_text = adapter.assert_text_visible("Welcome")
        print(f"== 断言：url contains 'dashboard.html' = {ok_url}")
        print(f"== 断言：text 'Welcome' visible = {ok_text}")

        if ok_url and ok_text:
            adapter.screenshot(str(shots_dir / "d1_login.png"))
            print("== D1 闭环 PASS ==")
            return 0
        print("== D1 闭环 FAIL ==")
        return 1
    finally:
        adapter.close()


if __name__ == "__main__":
    sys.exit(main())
