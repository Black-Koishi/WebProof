# -*- coding: utf-8 -*-
"""验证生产式部署：8010 直接 serve 前端 + API。"""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        page = await b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))

        # 1. 首页（SPA）
        await page.goto("http://localhost:8010/")
        await page.wait_for_timeout(5000)
        text = await page.locator("body").inner_text()
        print("首页 body 字数:", len(text), "| 含仪表盘:", "仪表盘" in text)
        print("KPI:", [x for x in ("项目", "运行中批次", "运行中样例") if x in text])

        # 2. API 健康（/api 前缀）
        import urllib.request
        with urllib.request.urlopen("http://localhost:8010/api/health", timeout=10) as r:
            print("API /api/health:", r.read().decode())

        # 3. 深链接刷新（BrowserRouter fallback）
        await page.goto("http://localhost:8010/projects")
        await page.wait_for_timeout(4000)
        t2 = await page.locator("body").inner_text()
        print("深链接 /projects 渲染:", len(t2) > 100, "| 含项目:", "项目" in t2)

        # 4. 截图静态
        import urllib.request
        try:
            with urllib.request.urlopen("http://localhost:8010/screenshots/", timeout=10) as r:
                print("screenshots 目录:", r.status)
        except Exception as e:
            print("screenshots:", type(e).__name__)

        print("pageerrors:", errors[:5])
        await b.close()


asyncio.run(main())
