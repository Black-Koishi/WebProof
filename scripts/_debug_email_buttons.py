# -*- coding: utf-8 -*-
"""诊断：email-inbox-forward 的「返回/发送」按钮在枚举里长什么样。"""
import asyncio
import sys

from playwright.async_api import async_playwright

sys.path.insert(0, ".")
from backend.infra.adapter_js import _ENUM_JS, _INIT_JS, _SEL


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        await page.add_init_script(_INIT_JS)
        await page.goto("http://localhost:8030/miniwob/email-inbox-forward.html")
        await page.wait_for_timeout(2500)
        await page.locator(".email-thread").first.click()      # 打开第一封邮件
        await page.wait_for_timeout(400)
        await page.locator("#email .email-forward").click()    # 点 Forward
        await page.wait_for_timeout(400)

        els = await page.evaluate(_ENUM_JS.replace("__SEL__", _SEL))
        print("forward 界面全部 span（按钮都是 span）:")
        for e in els:
            if e["tag"] == "span":
                print(f"  index={e['index']} text={e['text']!r} parent_text={e['parent_text']!r}")
        # 直接看这两个按钮的 DOM 属性和 CSS content
        for sel in ("#close-forward", "#send-forward"):
            info = await page.evaluate(
                """(sel) => {
                  const el = document.querySelector(sel);
                  const cs = getComputedStyle(el);
                  return {id: el.id, innerText: el.innerText, textContent: el.textContent,
                          css_content: cs.content, bg: cs.backgroundImage};
                }""", sel)
            print(sel, "->", info)
        await b.close()


asyncio.run(main())
