# -*- coding: utf-8 -*-
"""验证项目页布局：整页无滚动、左栏/右栏内部滚动。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page(viewport={"width": 1400, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:120]))
        await page.goto("http://localhost:8010/projects")
        await page.wait_for_timeout(5000)

        shell = await page.evaluate(
            "() => { const el = document.querySelector('.app-shell'); "
            "return {sh: el.scrollHeight, ch: el.clientHeight}; }"
        )
        print("app-shell scrollHeight == clientHeight:", shell["sh"] == shell["ch"], shell)

        listbox = await page.evaluate(
            "() => { const el = document.querySelector('.proj-list-scroll'); "
            "return el ? {sh: el.scrollHeight, ch: el.clientHeight, scrollable: el.scrollHeight > el.clientHeight} : null; }"
        )
        print("左栏列表:", listbox)

        body_scroll = await page.evaluate(
            "() => document.documentElement.scrollHeight == document.documentElement.clientHeight"
        )
        print("整页无滚动条:", body_scroll)
        print("errors:", errors[:5])
        await b.close()


asyncio.run(main())
