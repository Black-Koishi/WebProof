# -*- coding: utf-8 -*-
"""诊断 4：measure row 的实际类名与计算样式。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page(viewport={"width": 1600, "height": 900})
        await page.goto("http://localhost:8010/projects?project=11")
        await page.wait_for_timeout(5000)
        info = await page.evaluate(
            """() => {
              const wrap = document.querySelector('.proj-detail .table-wrap');
              const rows = wrap.querySelectorAll('tr');
              const out = [];
              rows.forEach((r, i) => {
                const cs = getComputedStyle(r);
                out.push({i, cls: r.className, h: r.offsetHeight, vis: cs.visibility, disp: cs.display, pos: cs.position});
              });
              return out;
            }"""
        )
        for r in info[:8]:
            print(r)
        await b.close()


asyncio.run(main())
