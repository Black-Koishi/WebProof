# -*- coding: utf-8 -*-
"""诊断：页面是否有「编辑」按钮和批次 timeout override 配置。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:150]))

        # 1. 测试用例页：编辑按钮
        await page.goto("http://localhost:5173/projects/11/tests/52")
        await page.wait_for_timeout(5000)
        body1 = await page.locator("body").inner_text()
        has_edit = await page.locator("button", has_text="编辑").count()
        print("用例页「编辑」按钮数:", has_edit)
        print("用例页含版本号 v:", " v" in body1 or "v2" in body1 or "v3" in body1)

        # 2. 项目页：勾选 + 运行选中 → 弹窗内容
        await page.goto("http://localhost:5173/projects/11")
        await page.wait_for_timeout(4000)
        cb = page.locator("input[type=checkbox]").first
        if await cb.count() > 0:
            await cb.click()
            await page.wait_for_timeout(800)
            btn = page.locator("button", has_text="运行选中")
            print("「运行选中」按钮数:", await btn.count())
            if await btn.count() > 0:
                await btn.first.click()
                await page.wait_for_timeout(1200)
                modal = await page.locator(".ant-modal").inner_text()
                print("批次弹窗含 Timeout 覆盖:", "Timeout" in modal or "覆盖" in modal)
                print("批次弹窗内容:", modal[:300].replace("\n", " | "))
        print("pageerrors:", errors)
        await b.close()


asyncio.run(main())
