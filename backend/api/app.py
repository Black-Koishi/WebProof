"""FastAPI 应用装配：生命周期、业务路由与前端静态托管。"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.errors import install_exception_handlers
from backend.api.routers import projects, run_tasks, runs, settings, system, test_cases
from backend.application import run_tasks as run_task_commands
from backend.persistence.sqlite import database

ROOT = Path(__file__).resolve().parents[2]
SCREENSHOTS_DIR = ROOT / "screenshots"
FRONTEND_DIST = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """初始化数据库，并在服务启动时回收异常中断的执行。

    Args:
        _app: 当前 FastAPI 应用；生命周期钩子不直接使用。

    Returns:
        供 FastAPI 使用的应用生命周期异步上下文。
    """
    database.initialize()
    interrupted = run_task_commands.recover_interrupted()
    if interrupted:
        print(f"[startup] 回收 {interrupted} 个中断的运行")
    yield


def create_app() -> FastAPI:
    """装配并返回完整 FastAPI 应用。

    Returns:
        完成路由、中间件和静态资源装配的 FastAPI 应用。
    """
    application = FastAPI(title="AI Web QA API", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_exception_handlers(application)
    for route_module in (system, projects, test_cases, run_tasks, runs, settings):
        application.include_router(route_module.router)

    SCREENSHOTS_DIR.mkdir(exist_ok=True)
    application.mount(
        "/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots",
    )
    if (FRONTEND_DIST / "assets").is_dir():
        application.mount(
            "/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets",
        )

    @application.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        """返回静态文件；其他前端路由统一回退到 SPA 入口。

        Args:
            full_path: 前端深链接对应的完整请求路径。

        Returns:
            匹配路径的静态文件响应或 SPA 入口响应。
        """
        if full_path:
            file = FRONTEND_DIST / full_path
            if file.is_file():
                return FileResponse(file)
        index = FRONTEND_DIST / "index.html"
        if not index.is_file():
            raise HTTPException(503, "前端尚未构建")
        return FileResponse(index)

    return application


app = create_app()
