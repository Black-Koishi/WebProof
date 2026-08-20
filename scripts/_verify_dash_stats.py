# -*- coding: utf-8 -*-
"""验证仪表盘统计区。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:150]))
        await page.goto("http://localhost:8010/")
        await page.wait_for_timeout(5000)
        text = await page.locator("body").inner_text()
        for label in ("运行中", "项目", "测试用例", "批次", "运行", "通过", "失败", "待复核"):
            print(f"{label}: {label in text}")
        print("分布条存在:", await page.locator(".stacked").count() == 1)
        print("errors:", errors[:5])
        await b.close()


asyncio.run(main())
