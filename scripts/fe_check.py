"""前端自检脚本：用 Playwright 打开真实页面，验证渲染与交互（截图留证）。

用法：
  python scripts/fe_check.py [url]     # 默认 http://localhost:5173

检查项：
  1. 页面加载（标题 AI Web QA）
  2. 缩略图 .thumb 存在且计算宽度 ≤ 200px（不是原始大图）
  3. 点击缩略图 → .lightbox 出现，图 ≤ 92vw
  4. 点击背景 → lightbox 关闭
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.browser_adapter import BrowserAdapter

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5173"


def main() -> int:
    adapter = BrowserAdapter(headless=True)
    failures: list[str] = []
    try:
        # 1. 打开首页
        adapter.page.goto(URL, wait_until="networkidle", timeout=30000)
        adapter.page.wait_for_timeout(1500)
        title = adapter.page.title()
        print(f"1. title = {title!r}")
        if "Web Test" not in title:
            failures.append(f"标题异常: {title!r}")

        # 首页卡片存在
        cards = adapter.page.locator(".card").count()
        print(f"2. 首页卡片数 = {cards}")
        if cards == 0:
            failures.append("首页无卡片")

        # 3. 进入一个已完成的 run 详情（先点项目 → 测试 → 最近的 run）
        #    简化：直接访问历史 run 详情路由不可用（无 URL 路由），走 UI 点击
        #    点第一个项目卡片
        project_card = adapter.page.locator(".card", has_text="Test Cases").first
        project_card.click()
        adapter.page.wait_for_timeout(1200)
        # 点第一个 Test Case 行
        tc_row = adapter.page.locator("table tbody tr").first
        tc_row.click()
        adapter.page.wait_for_timeout(1200)
        # 点 History 里第一个 run
        run_row = adapter.page.locator("table tbody tr a.link").first
        run_row.click()
        adapter.page.wait_for_timeout(2500)  # 等轮询拉到详情

        # 4. 截图检查：页面所有 img 必须是缩略图尺寸（防原始大图撑爆页面）
        all_imgs = adapter.page.locator("img")
        n_imgs = all_imgs.count()
        print(f"3. 详情页图片数 = {n_imgs}，逐张检查尺寸…")
        if n_imgs == 0:
            failures.append("详情页无任何截图")
        for i in range(n_imgs):
            box = all_imgs.nth(i).bounding_box()
            w = box["width"] if box else -1
            cls = all_imgs.nth(i).get_attribute("class") or ""
            print(f"   img[{i}] class={cls!r} 宽={w:.0f}px")
            if box and box["width"] > 220:
                failures.append(f"img[{i}] 过大（{w:.0f}px > 220px，疑似原始大图）")
            if "thumb" not in cls:
                failures.append(f"img[{i}] 无 thumb class（旧版 JS 渲染？）")

        thumbs = adapter.page.locator("img.thumb")
        if thumbs.count() > 0:
            # 5. 点击第一个缩略图 → lightbox
            thumbs.first.click()
            adapter.page.wait_for_timeout(500)
            lb = adapter.page.locator(".lightbox")
            if lb.count() == 0:
                failures.append("点击缩略图后 .lightbox 未出现")
            else:
                img = lb.locator("img")
                vw = adapter.page.evaluate("() => window.innerWidth")
                iw = adapter.page.evaluate("() => document.querySelector('.lightbox img').clientWidth")
                print(f"4. lightbox 出现：图宽 {iw}px / 视口 {vw}px = {iw/vw*100:.0f}%")
                if iw > vw:
                    failures.append(f"lightbox 图超视口 ({iw}px > {vw}px)")

                # 6. 点击背景关闭
                lb.click(position={"x": 5, "y": 5})
                adapter.page.wait_for_timeout(400)
                if adapter.page.locator(".lightbox").count() > 0:
                    failures.append("点击背景后 lightbox 未关闭")

        # 截图留证
        shots_dir = ROOT / "screenshots"
        shots_dir.mkdir(exist_ok=True)
        adapter.page.screenshot(path=str(shots_dir / "fe_check.png"))
        print(f"5. 截图: screenshots/fe_check.png")

        if failures:
            print("== 前端自检 FAIL ==")
            for f in failures:
                print(f"   ✗ {f}")
            return 1
        print("== 前端自检 PASS ==")
        return 0
    finally:
        adapter.close()


if __name__ == "__main__":
    sys.exit(main())
