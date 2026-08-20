# -*- coding: utf-8 -*-
"""诊断 3：点击「开始时间」列头排序，复现白屏。"""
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

        # 点击「开始时间」列头文字（排序）
        th = page.get_by_role("columnheader", name="开始时间")
        await th.click()
        await page.wait_for_timeout(1500)

        text = await page.locator("body").inner_text()
        print("body 前 50 字:", text[:50].replace("\n", " "))
        print("body 总字数:", len(text))
        print("\n=== errors ===")
        for e in errors[:15]:
            print(e)
        await b.close()


asyncio.run(main())
