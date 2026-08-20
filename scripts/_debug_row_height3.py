# -*- coding: utf-8 -*-
"""诊断 3：表头底部 vs 第一行顶部间隙。"""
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
              const header = wrap.querySelector('.ant-table-header');
              const thead = wrap.querySelector('.ant-table-thead');
              const body = wrap.querySelector('.ant-table-body');
              const first = wrap.querySelector('.ant-table-tbody tr.ant-table-row');
              const measure = wrap.querySelector('.ant-table-measure-row');
              const hb = thead ? thead.getBoundingClientRect().bottom : null;
              const ft = first ? first.getBoundingClientRect().top : null;
              return {
                headerEl: header ? {h: header.offsetHeight, top: header.getBoundingClientRect().top} : null,
                theadBottom: hb,
                firstTop: ft,
                gap: hb != null && ft != null ? ft - hb : null,
                bodyTop: body ? body.getBoundingClientRect().top : null,
                measureH: measure ? measure.offsetHeight : null,
              };
            }"""
        )
        print(info)
        await b.close()


asyncio.run(main())
