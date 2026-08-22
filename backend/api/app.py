"""FastAPI 应用装配：生命周期、业务路由与前端静态托管。"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.errors import install_exception_handlers
from backend.api.routers import projects, run_tasks, runs, settings, system, test_cases
from backend.infra.db import init_db
from backend.services import run_service

ROOT = Path(__file__).resolve().parents[2]
SCREENSHOTS_DIR = ROOT / "screenshots"
FRONTEND_DIST = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    interrupted = run_service.recover_interrupted_runs()
    if interrupted:
        print(f"[startup] 回收 {interrupted} 个中断的运行")
    yield


def create_app() -> FastAPI:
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
