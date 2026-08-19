"""Demo 被测站点：纯静态多页，供 Web Test Agent 作为测试目标。

启动：uvicorn demo_site.server:app --port 8000
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Demo Site (被测对象)")


@app.get("/reset")
def reset():
    """一键重置：跳转到重置页，重置页会清空浏览器端状态。"""
    return RedirectResponse("/reset.html")


# 静态页面挂载在根路径（必须最后注册，避免吞掉 /reset）
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
