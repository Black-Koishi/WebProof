# -*- coding: utf-8 -*-
"""诊断 2：表头高度 + 表格内所有 tr + 上方元素间距。"""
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
              const thead = wrap.querySelector('.ant-table-thead tr');
              const tds = wrap.querySelectorAll('.ant-table-tbody tr.ant-table-row td');
              const first = wrap.querySelector('.ant-table-tbody tr.ant-table-row');
              // 表格上方紧邻元素
              const prev = wrap.previousElementSibling;
              return {
                wrapTop: wrap.getBoundingClientRect().top,
                theadH: thead ? thead.offsetHeight : null,
                firstRowTop: first ? first.getBoundingClientRect().top : null,
                firstRowH: first ? first.offsetHeight : null,
                firstTdPaddings: tds.length ? [...tds].slice(0, 5).map(t => getComputedStyle(t).padding) : [],
                prevEl: prev ? {cls: prev.className, h: prev.offsetHeight} : null,
              };
            }"""
        )
        print(info)
        await b.close()


asyncio.run(main())
