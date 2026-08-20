# -*- coding: utf-8 -*-
"""诊断 2：点击筛选图标 -> 展开 RangePicker 日期面板，抓错误。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(f"[console {m.type}] {m.text[:400]}") if m.type == "error" else None)

        await page.goto("http://localhost:5173/")
        await page.wait_for_timeout(5000)

        # 1. 点击「开始时间」筛选图标
        th = page.locator("th.ant-table-cell", has_text="开始时间")
        await th.locator(".ant-table-filter-trigger").click()
        await page.wait_for_timeout(1000)
        print("step1: dropdown count =", await page.locator(".ant-dropdown:visible").count())

        # 2. 点击 RangePicker 输入框（展开日期面板）
        picker = page.locator(".ant-dropdown:visible .ant-picker").first
        print("step2: picker count =", await picker.count())
        if await picker.count() > 0:
            await picker.click()
            await page.wait_for_timeout(1500)
            print("step2b: 日期面板 count =", await page.locator(".ant-picker-dropdown:visible").count())

        # 3. body 是否白屏
        text = await page.locator("body").inner_text()
        print("step3: body 前 60 字:", text[:60].replace("\n", " "))

        print("\n=== errors ===")
        for e in errors[:15]:
            print(e)
        await b.close()


asyncio.run(main())
