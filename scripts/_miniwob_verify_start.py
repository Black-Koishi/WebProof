# -*- coding: utf-8 -*-
"""验证 MiniWoB core.js 本地修改：页面加载即自动开始任务（无 START 覆盖层）、
任务元素与 query 立即生成、点击正确目标后 reward 结算显示。"""
import asyncio, sys
from playwright.async_api import async_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "click-button.html"

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 900, "height": 600})
        await page.goto(f"http://localhost:8030/miniwob/{PAGE}", wait_until="load")
        await page.wait_for_timeout(2500)

        cover = await page.eval_on_selector_all("#sync-task-cover", "els => els.map(e => getComputedStyle(e).display)")
        query = await page.eval_on_selector("#query", "el => el ? el.textContent.trim() : '(none)'")
        area_html = await page.eval_on_selector("#area", "el => el ? el.innerHTML.slice(0, 300) : '(none)'")
        reward = await page.eval_on_selector("#reward-display", "el => el ? el.textContent.replace(/\\s+/g, ' ').trim() : '(none)'")
        timer = await page.eval_on_selector("#timer-countdown", "el => el ? el.textContent.trim() : '(none)'")
        print("cover display:", cover)
        print("query       :", query)
        print("area        :", area_html)
        print("reward HUD  :", reward)
        print("timer       :", timer)

        # 点击 area 里第一个可见 button，触发 endEpisode，观察结算
        n_btn = await page.locator("#area button").count()
        print("buttons in area:", n_btn)
        if n_btn > 0:
            await page.locator("#area button").first.click()
            await page.wait_for_timeout(1500)
            reward2 = await page.eval_on_selector("#reward-display", "el => el ? el.textContent.replace(/\\s+/g, ' ').trim() : '(none)'")
            timer2 = await page.eval_on_selector("#timer-countdown", "el => el ? el.textContent.trim() : '(none)'")
            done = await page.evaluate("() => WOB_DONE_GLOBAL")
            raw = await page.evaluate("() => WOB_RAW_REWARD_GLOBAL")
            print("after click: reward HUD:", reward2)
            print("after click: timer:", timer2)
            print("after click: WOB_DONE_GLOBAL:", done, "WOB_RAW_REWARD_GLOBAL:", raw)
        await browser.close()

asyncio.run(main())
