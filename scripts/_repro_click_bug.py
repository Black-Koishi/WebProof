# -*- coding: utf-8 -*-
"""复现 el.click is not a function：在 ascending-numbers 页面上收集元素并检查 click 可用性。"""
import asyncio
from playwright.async_api import async_playwright

_INIT_JS = """
window.__agentListeners = new WeakSet();
const __origAdd = EventTarget.prototype.addEventListener;
EventTarget.prototype.addEventListener = function(type, ...rest) {
  try {
    if (typeof type === 'string' &&
        ['click','mousedown','mouseup','dblclick','input','change','submit',
         'keydown','keyup','focus','dragstart','drop','pointerdown',
         'touchstart','contextmenu','mouseover','mouseenter'].includes(type) &&
        this instanceof Element) {
      window.__agentListeners.add(this);
    }
  } catch (e) {}
  return __origAdd.call(this, type, ...rest);
};
window.__agentCollect = function(sel) {
  const els = [];
  const seen = new Set();
  document.querySelectorAll(sel).forEach((el) => { seen.add(el); els.push(el); });
  const skip = new Set(['script','style','meta','link','br','hr','noscript',
                        'template','title','head','html','body']);
  document.querySelectorAll('body *').forEach((el) => {
    if (seen.has(el) || skip.has(el.tagName.toLowerCase())) return;
    let hasInlineHandler = false;
    for (const a of el.attributes) {
      if (a.name.startsWith('on')) { hasInlineHandler = true; break; }
    }
    if (hasInlineHandler || el.hasAttribute('tabindex') ||
        el.hasAttribute('contenteditable') ||
        el.getAttribute('draggable') === 'true' ||
        (window.__agentListeners && window.__agentListeners.has(el))) {
      els.push(el);
    }
  });
  return els;
};
"""

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_init_script(_INIT_JS)
        await page.goto("http://localhost:8030/miniwob/ascending-numbers.html", wait_until="load")
        await page.wait_for_timeout(2000)
        bad = await page.evaluate("""() => {
          const els = window.__agentCollect('button, a, input, select, textarea, label, img, [role]');
          const bad = [];
          els.forEach((el, i) => {
            if (typeof el.click !== 'function') {
              bad.push({i, tag: el.tagName, ns: el.namespaceURI, text: (el.textContent||'').trim().slice(0,20),
                        hasClick: typeof el.click});
            }
          });
          return {total: els.length, bad};
        }""")
        print("total:", bad["total"])
        for b in bad["bad"][:20]:
            print(b)
        await browser.close()

asyncio.run(main())
