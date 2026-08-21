"""FastAPI 表现层：项目、测试、统一运行任务、报告与模型设置。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.infra.db import init_db
from backend.services import run_service, settings_service

init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    interrupted = run_service.recover_interrupted_runs()
    if interrupted:
        print(f"[startup] 回收 {interrupted} 个中断的运行")
    yield


app = FastAPI(title="AI Web QA API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_ROOT = Path(__file__).resolve().parents[2]
_SHOTS_DIR = _ROOT / "screenshots"
_SHOTS_DIR.mkdir(exist_ok=True)
app.mount("/screenshots", StaticFiles(directory=str(_SHOTS_DIR)), name="screenshots")

_FE_DIST = _ROOT / "frontend" / "dist"
if (_FE_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_FE_DIST / "assets")), name="assets")


def _service_error(exc: Exception, *, not_found: bool = False):
    if isinstance(exc, run_service.ModelNotConfiguredError):
        raise HTTPException(409, detail={
            "code": "MODEL_NOT_CONFIGURED",
            "message": str(exc),
        })
    if isinstance(exc, run_service.ConflictError):
        raise HTTPException(409, detail={"code": "CONFLICT", "message": str(exc)})
    if not_found:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": str(exc)})
    raise HTTPException(400, detail={"code": "INVALID_REQUEST", "message": str(exc)})


class ProjectIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    base_url: str = Field(default="http://localhost:8000", min_length=1)


class TestCaseCreateIn(BaseModel):
    project_id: int
    name: str = Field(min_length=1)
    start_url: str = ""
    goal: str = Field(min_length=1)
    assertions: list[dict] = []
    max_steps: int = Field(default=25, ge=1, le=100)
    timeout: int = Field(default=120, ge=1, le=3600)


class TestCaseUpdateIn(BaseModel):
    name: str = Field(min_length=1)
    start_url: str = ""
    goal: str = Field(min_length=1)
    assertions: list[dict] = []
    max_steps: int = Field(default=25, ge=1, le=100)
    timeout: int = Field(default=120, ge=1, le=3600)


class RunIn(BaseModel):
    test_case_id: int
    max_steps: Optional[int] = Field(default=None, ge=1, le=100)
    timeout: Optional[int] = Field(default=None, ge=1, le=3600)


class RunTaskCaseIn(BaseModel):
    test_case_id: int
    max_steps: Optional[int] = Field(default=None, ge=1, le=100)
    timeout: Optional[int] = Field(default=None, ge=1, le=3600)


class RunTaskIn(BaseModel):
    project_id: int
    name: str = ""
    description: str = ""
    test_cases: list[RunTaskCaseIn] = Field(min_length=1)
    concurrency: int = Field(default=1, ge=1, le=20)


class BatchIn(BaseModel):
    project_id: int
    name: str = Field(min_length=1)
    description: str = ""
    test_case_ids: list[int] = Field(min_length=1)
    concurrency: int = Field(default=1, ge=1, le=20)
    run_configs: Optional[dict] = None


class ReviewIn(BaseModel):
    verdict: Literal["passed", "failed"]
    note: str = ""


class ModelSettingIn(BaseModel):
    enabled: bool = True
    model_name: str = ""
    base_url: str = ""
    api_key: str = ""
    protocol: Literal["openai", "anthropic"] = "openai"  # openai 兼容 / anthropic 类接口


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/system/capacity")
def system_capacity() -> dict:
    """感知机器可用内存，返回建议的最大并发度（供前端限制批量并发设置）。"""
    return run_service.system_capacity()


@app.get("/api/stats")
def get_stats() -> dict:
    return run_service.get_global_stats()


@app.get("/api/dashboard")
def get_dashboard(period: str = "7d") -> dict:
    try:
        return run_service.get_dashboard(period)
    except ValueError as exc:
        _service_error(exc)


# ── Projects ─────────────────────────────────────────
@app.post("/api/projects", status_code=201)
def create_project(body: ProjectIn) -> dict:
    try:
        return run_service.create_project(**body.model_dump())
    except ValueError as exc:
        _service_error(exc)


@app.get("/api/projects")
def list_projects(scope: str = "active") -> list[dict]:
    try:
        return run_service.list_projects(scope)
    except ValueError as exc:
        _service_error(exc)


@app.get("/api/projects/{project_id}")
def get_project(project_id: int, test_scope: str = "active") -> dict:
    result = run_service.get_project_overview(project_id, test_scope)
    if result is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "项目不存在"})
    return result


@app.put("/api/projects/{project_id}")
def update_project(project_id: int, body: ProjectIn) -> dict:
    try:
        return run_service.update_project(project_id, **body.model_dump())
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


@app.post("/api/projects/{project_id}/archive")
def archive_project(project_id: int) -> dict:
    try:
        return run_service.archive_project(project_id)
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


@app.post("/api/projects/{project_id}/restore")
def restore_project(project_id: int) -> dict:
    try:
        return run_service.restore_project(project_id)
    except ValueError as exc:
        _service_error(exc, not_found=True)


# ── Test cases ───────────────────────────────────────
@app.post("/api/test-cases", status_code=201)
def create_test_case(body: TestCaseCreateIn) -> dict:
    try:
        return run_service.create_test_case(**body.model_dump())
    except ValueError as exc:
        _service_error(exc)


@app.get("/api/test-cases")
def list_test_cases(project_id: Optional[int] = None, scope: str = "active") -> list[dict]:
    return run_service.list_test_cases(project_id=project_id, scope=scope)


@app.get("/api/test-cases/{test_case_id}")
def get_test_case(test_case_id: int) -> dict:
    result = run_service.get_test_case(test_case_id)
    if result is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "测试不存在"})
    return result


@app.put("/api/test-cases/{test_case_id}")
def update_test_case(test_case_id: int, body: TestCaseUpdateIn) -> dict:
    try:
        return run_service.update_test_case(test_case_id, **body.model_dump())
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


@app.get("/api/test-cases/{test_case_id}/revisions")
def list_revisions(test_case_id: int) -> list[dict]:
    return run_service.list_test_case_revisions(test_case_id)


@app.post("/api/test-cases/{test_case_id}/copy", status_code=201)
def copy_test_case(test_case_id: int) -> dict:
    try:
        return run_service.copy_test_case(test_case_id)
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


@app.post("/api/test-cases/{test_case_id}/archive")
def archive_test_case(test_case_id: int) -> dict:
    try:
        return run_service.archive_test_case(test_case_id)
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


@app.post("/api/test-cases/{test_case_id}/restore")
def restore_test_case(test_case_id: int) -> dict:
    try:
        return run_service.restore_test_case(test_case_id)
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


# ── Unified run tasks ────────────────────────────────
@app.post("/api/run-tasks", status_code=201)
def create_run_task(body: RunTaskIn) -> dict:
    try:
        return run_service.create_run_task(
            body.project_id, body.name,
            [case.model_dump(exclude_none=True) for case in body.test_cases],
            body.concurrency, body.description,
        )
    except ValueError as exc:
        _service_error(exc)


@app.get("/api/run-tasks")
def list_run_tasks(project_id: Optional[int] = None, status: Optional[str] = None,
                   q: Optional[str] = None, kind: Optional[str] = None,
                   page: Optional[int] = Query(default=None, ge=1),
                   page_size: Optional[int] = Query(default=None, ge=1, le=100)) -> object:
    if page is not None or page_size is not None:
        return run_service.list_run_tasks_page(
            project_id=project_id, status=status, q=q, kind=kind,
            page=page or 1, page_size=page_size or 20,
        )
    return run_service.list_run_tasks(project_id=project_id, status=status, q=q, kind=kind)


@app.get("/api/run-tasks/{task_ref}")
def get_run_task(task_ref: str,
                 page: Optional[int] = Query(default=None, ge=1),
                 page_size: Optional[int] = Query(default=None, ge=1, le=100),
                 status: Optional[str] = None) -> dict:
    result = (
        run_service.get_run_task_page(
            task_ref, page=page or 1, page_size=page_size or 20, status=status
        )
        if page is not None or page_size is not None or status is not None
        else run_service.get_run_task(task_ref)
    )
    if result is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "运行任务不存在"})
    return result


@app.post("/api/run-tasks/{task_ref}/cancel")
def cancel_run_task(task_ref: str) -> dict:
    if not run_service.cancel_task(task_ref):
        raise HTTPException(409, detail={"code": "NOT_RUNNING", "message": "运行任务已结束或不存在"})
    return {"ref": task_ref, "status": "cancelled"}


# ── Runs ─────────────────────────────────────────────
@app.post("/api/runs", status_code=201)
def start_run(body: RunIn) -> dict:
    try:
        return run_service.start_run(body.test_case_id, body.timeout, body.max_steps)
    except ValueError as exc:
        _service_error(exc)


@app.get("/api/runs")
def list_runs(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
              status: Optional[str] = None, batch_id: Optional[int] = None,
              q: Optional[str] = None,
              page: Optional[int] = Query(default=None, ge=1),
              page_size: Optional[int] = Query(default=None, ge=1, le=100)) -> object:
    if page is not None or page_size is not None:
        return run_service.list_runs_page(
            test_case_id, project_id, status, batch_id, q,
            page=page or 1, page_size=page_size or 20,
        )
    return run_service.list_runs(test_case_id, project_id, status, batch_id, q)


@app.get("/api/runs/{run_id}")
def get_run(run_id: int) -> dict:
    result = run_service.get_run(run_id)
    if result is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "运行不存在"})
    return result


@app.post("/api/runs/{run_id}/review")
def review_run(run_id: int, body: ReviewIn) -> dict:
    try:
        return run_service.review_run(run_id, body.verdict, body.note)
    except ValueError as exc:
        _service_error(exc, not_found="not found" in str(exc))


# ── Batch compatibility ─────────────────────────────
@app.post("/api/batches", status_code=201)
def create_batch(body: BatchIn) -> dict:
    try:
        return run_service.create_batch(**body.model_dump())
    except ValueError as exc:
        _service_error(exc)


@app.get("/api/batches")
def list_batches(project_id: Optional[int] = None) -> list[dict]:
    return run_service.list_batches(project_id)


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: int) -> dict:
    result = run_service.get_batch(batch_id)
    if result is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "批量任务不存在"})
    return result


@app.post("/api/batches/{batch_id}/cancel")
def cancel_batch(batch_id: int) -> dict:
    if not run_service.cancel_batch(batch_id):
        raise HTTPException(409, detail={"code": "NOT_RUNNING", "message": "任务已结束或不存在"})
    return {"id": batch_id, "status": "cancelled"}


# ── Model settings ───────────────────────────────────
@app.get("/api/settings/models")
def get_model_settings() -> dict:
    return settings_service.list_public_settings()


@app.post("/api/settings/models/{kind}/test")
def test_model_setting(kind: Literal["agent", "vision"], body: ModelSettingIn) -> dict:
    return settings_service.test_connection(kind, **body.model_dump())


@app.put("/api/settings/models/{kind}")
def save_model_setting(kind: Literal["agent", "vision"], body: ModelSettingIn) -> dict:
    try:
        result = settings_service.save_setting(kind, **body.model_dump())
        from backend.reasoning.llm import clear_caches
        clear_caches()
        return result
    except ValueError as exc:
        _service_error(exc)


# ── SPA fallback ─────────────────────────────────────
@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str):
    if full_path:
        file = _FE_DIST / full_path
        if file.is_file():
            return FileResponse(file)
    index = _FE_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(503, "前端尚未构建")
    return FileResponse(index)
