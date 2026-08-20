# -*- coding: utf-8 -*-
"""诊断：项目页用例表格行高是否一致。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page(viewport={"width": 1600, "height": 900})
        await page.goto("http://localhost:8010/projects?project=11")
        await page.wait_for_timeout(5000)
        heights = await page.evaluate(
            """() => {
              const rows = document.querySelectorAll('.ant-table-tbody tr.ant-table-row');
              return [...rows].slice(0, 6).map((r) => ({
                h: r.offsetHeight,
                html: r.innerHTML.slice(0, 120),
              }));
            }"""
        )
        for i, r in enumerate(heights):
            print(f"行{i}: height={r['h']} | {r['html'][:100]}")
        await b.close()


asyncio.run(main())
