# -*- coding: utf-8 -*-
"""实测：to_llm_json() 相比 model_dump_json() 的 token 节省。"""
import asyncio
import sys

from playwright.async_api import async_playwright

sys.path.insert(0, ".")
from backend.domain.contracts import PageSnapshot
from backend.infra.adapter_js import _ENUM_JS, _INIT_JS, _SEL


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        await page.add_init_script(_INIT_JS)
        await page.goto("http://localhost:8030/miniwob/book-flight.html")
        await page.wait_for_timeout(2500)

        els = await page.evaluate(_ENUM_JS.replace("__SEL__", _SEL))
        body = await page.evaluate("() => document.body ? document.body.innerText : ''")
        snap = PageSnapshot(
            url=page.url, title=await page.title(), elements=els,
            body_text=body[:1500],
        )
        old = snap.model_dump_json()
        new = snap.to_llm_json()
        print(f"model_dump_json: {len(old)} 字符")
        print(f"to_llm_json:     {len(new)} 字符  (省 {100*(1-len(new)/len(old)):.0f}%)")
        await b.close()


asyncio.run(main())
