# -*- coding: utf-8 -*-
"""诊断：运行中心点击「开始时间」筛选白屏。抓 pageerror + console。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        errors = []
        logs = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: logs.append(f"{m.type}: {m.text[:300]}") if m.type == "error" else None)

        await page.goto("http://localhost:5173/")
        await page.wait_for_timeout(4000)
        # 找到「开始时间」列头的筛选图标并点击
        headers = await page.locator("th.ant-table-cell").all_inner_texts()
        print("表头:", headers)
        th = page.locator("th.ant-table-cell", has_text="开始时间")
        await th.locator(".ant-table-filter-trigger").click()
        await page.wait_for_timeout(2000)
        # 检查 dropdown 是否渲染
        dd = await page.locator(".ant-dropdown").count()
        print("dropdown 数量:", dd)
        body = await page.locator("body").inner_text()
        print("body 前 100 字:", body[:100])

        print("\n=== pageerror ===")
        for e in errors[:10]:
            print(e)
        print("=== console error ===")
        for l in logs[:10]:
            print(l)
        await b.close()


asyncio.run(main())
