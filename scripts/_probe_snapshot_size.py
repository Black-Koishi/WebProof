# -*- coding: utf-8 -*-
"""实测：一次决策的 prompt 里，快照 JSON 有多大、哪些字段是冗余的。"""
import asyncio
import json
import sys

from playwright.async_api import async_playwright

sys.path.insert(0, ".")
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

        # 完整字段（当前传给 LLM 的样子）
        full = json.dumps(els, ensure_ascii=False)
        # 精简字段：只保留 LLM 决策真正需要的
        keep = ("index", "tag", "type", "text", "checked", "parent_text", "options")
        slim = [{k: e[k] for k in keep if e.get(k)} for e in els]
        slim_s = json.dumps(slim, ensure_ascii=False)

        print(f"元素数: {len(els)}")
        print(f"完整元素 JSON: {len(full)} 字符")
        print(f"精简后 JSON:   {len(slim_s)} 字符  (省 {100*(1-len(slim_s)/len(full)):.0f}%)")
        print(f"body_text: {len(body)} 字符")
        # 各字段的空值占比
        for field in ("enabled", "visible", "type", "placeholder", "checked", "parent_text", "options", "role", "frame_id"):
            n_empty = sum(1 for e in els if not e.get(field))
            print(f"  字段 {field:<12} 空值 {n_empty}/{len(els)}")
        await b.close()


asyncio.run(main())
