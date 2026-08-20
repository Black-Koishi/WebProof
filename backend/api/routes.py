"""Web Test Agent 后端 API（D4 产出，复用项目一 FastAPI 分层）。

路由只做参数校验与 HTTP，业务在 run_service；QARuntime 在后台线程执行
（MVP runtime，不引任务队列）。
"""
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.services import run_service
from backend.infra.db import init_db

init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：服务真正启动时回收僵尸 run（import 不触发副作用）。"""
    # 服务真正启动时才回收僵尸 run（上个进程被杀留下的 running 状态）。
    # 放在 lifespan 而非模块顶层：import 模块不应有破坏性副作用（否则
    # 任何 import backend.api 都会把正在执行的 run 误标为 error）。
    _interrupted = run_service.recover_interrupted_runs()
    if _interrupted:
        print(f"[startup] 回收 {_interrupted} 个中断的 run（服务重启前遗留的 running 状态）")
    yield


app = FastAPI(title="Web Test Agent API",
              description="Project / Test Case / Run / Result 四对象",
              lifespan=lifespan)

# D5 前端（React dev server）跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 截图静态目录（Run Detail 页 <img> 加载执行证据）。
# routes.py 在 backend/api/ 下，parents[2] 才是项目根（分层后多了一层）；
# run_executor 以相对路径把截图写到项目根/screenshots。
from pathlib import Path
_SHOTS_DIR = Path(__file__).resolve().parents[2] / "screenshots"
_SHOTS_DIR.mkdir(exist_ok=True)
app.mount("/screenshots", StaticFiles(directory=str(_SHOTS_DIR)), name="screenshots")

# 前端构建产物静态托管（生产式部署：不再依赖 Vite dev server）
_FE_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (_FE_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_FE_DIST / "assets")), name="assets")


# ── 请求模型 ─────────────────────────────────────────
class ProjectIn(BaseModel):
    """新建项目的请求体。"""
    name: str = Field(min_length=1)
    description: str = ""
    base_url: str = "http://localhost:8000"  # 被测网站地址（PRD：用户给出网站地址）


class TestCaseIn(BaseModel):
    """新建测试用例的请求体（含护栏参数）。"""
    project_id: int
    name: str = Field(min_length=1)
    start_url: str = ""  # 允许留空：空 = 直接测网站根地址
    goal: str = Field(min_length=1)
    assertions: list[dict] = []
    max_steps: int = Field(default=25, ge=1, le=100)
    timeout: int = Field(default=120, ge=1, le=600)


class RunIn(BaseModel):
    """触发一次 run 的请求体。"""
    test_case_id: int


# ── Project ──────────────────────────────────────────
@app.get("/api/health")
def health() -> dict:
    """健康检查。"""
    return {"status": "ok"}


@app.get("/api/stats")
def get_stats() -> dict:
    """GET /stats：全局统计（仪表盘）。"""
    return run_service.get_global_stats()


@app.post("/api/projects", status_code=201)
def create_project(body: ProjectIn) -> dict:
    """POST /projects：创建项目。"""
    return run_service.create_project(body.name, base_url=body.base_url,
                                      description=body.description)


@app.get("/api/projects")
def list_projects() -> list[dict]:
    """GET /projects：列出所有项目。"""
    return run_service.list_projects()


@app.get("/api/projects/{project_id}")
def get_project_overview(project_id: int) -> dict:
    """GET /projects/{id}：项目概览。"""
    d = run_service.get_project_overview(project_id)
    if d is None:
        raise HTTPException(404, f"project {project_id} not found")
    return d


# ── Test Case ────────────────────────────────────────
@app.post("/api/test-cases", status_code=201)
def create_test_case(body: TestCaseIn) -> dict:
    """POST /test-cases：创建测试用例。"""
    # 校验 project 存在
    projects = run_service.list_projects()
    if not any(p["id"] == body.project_id for p in projects):
        raise HTTPException(404, f"project {body.project_id} not found")
    return run_service.create_test_case(**body.model_dump())


@app.get("/api/test-cases")
def list_test_cases() -> list[dict]:
    """GET /test-cases：列出所有测试用例。"""
    return run_service.list_test_cases()


@app.get("/api/test-cases/{test_case_id}")
def get_test_case(test_case_id: int) -> dict:
    """GET /test-cases/{id}：单个测试用例。"""
    tc = run_service.get_test_case(test_case_id)
    if tc is None:
        raise HTTPException(404, f"test_case {test_case_id} not found")
    return tc


@app.put("/api/test-cases/{test_case_id}")
def update_test_case(test_case_id: int, body: TestCaseIn) -> dict:
    """PUT /test-cases/{id}：编辑测试用例（自动产生新版本，只影响未来运行）。"""
    try:
        return run_service.update_test_case(test_case_id, **body.model_dump(exclude={"project_id"}))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/test-cases/{test_case_id}/revisions")
def list_test_case_revisions(test_case_id: int) -> list[dict]:
    """GET /test-cases/{id}/revisions：版本历史。"""
    return run_service.list_test_case_revisions(test_case_id)


# ── Run ──────────────────────────────────────────────
@app.post("/api/runs", status_code=201)
def start_run(body: RunIn) -> dict:
    """POST /runs：触发一次 run（后台执行）。"""
    try:
        return run_service.start_run(body.test_case_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/runs")
def list_runs(
    test_case_id: Optional[int] = None,
    project_id: Optional[int] = None,
    status: Optional[str] = None,
    batch_id: Optional[int] = None,
    q: Optional[str] = None,
) -> list[dict]:
    """GET /runs：run 列表（可按 test_case/项目/状态/批次/名称过滤）。"""
    return run_service.list_runs(
        test_case_id=test_case_id, project_id=project_id,
        status=status, batch_id=batch_id, q=q,
    )


@app.get("/api/runs/{run_id}")
def get_run(run_id: int) -> dict:
    """GET /runs/{id}：run 详情（含全部步骤）。"""
    run = run_service.get_run(run_id)
    if run is None:
        raise HTTPException(404, f"run {run_id} not found")
    return run


# ── Batch ────────────────────────────────────────────
class BatchIn(BaseModel):
    """创建批次的请求体。"""
    project_id: int
    name: str = Field(min_length=1)
    description: str = ""
    test_case_ids: list[int] = Field(min_length=1)
    concurrency: int = Field(default=1, ge=1)
    run_configs: Optional[dict] = None  # 逐用例执行配置覆盖 {"tc_id": {"timeout":..., "max_steps":...}}


@app.post("/api/batches", status_code=201)
def create_batch(body: BatchIn) -> dict:
    """POST /batches：创建批次并启动并行调度。"""
    try:
        return run_service.create_batch(**body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/batches")
def list_batches(project_id: Optional[int] = None) -> list[dict]:
    """GET /batches：批次列表（可按项目过滤）。"""
    return run_service.list_batches(project_id=project_id)


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: int) -> dict:
    """GET /batches/{id}：批次详情（含子 runs）。"""
    b = run_service.get_batch(batch_id)
    if b is None:
        raise HTTPException(404, f"batch {batch_id} not found")
    return b


@app.post("/api/batches/{batch_id}/cancel")
def cancel_batch(batch_id: int) -> dict:
    """POST /batches/{id}/cancel：取消批次（立即中断）。"""
    if not run_service.cancel_batch(batch_id):
        raise HTTPException(404, f"batch {batch_id} not found or not running")
    return {"id": batch_id, "status": "cancelling"}


# ── 前端 SPA 托管（构建产物，替代 Vite dev server）─────
# 必须放在所有 API 路由之后：API（/api/*）优先匹配，其余路径回退到
# 前端静态文件或 index.html（BrowserRouter 深链接刷新依赖此回退）。
from fastapi.responses import FileResponse


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str):
    """SPA 回退：存在的静态文件直接返回，其余返回 index.html 交给前端路由。"""
    if full_path:
        file = _FE_DIST / full_path
        if file.is_file():
            return FileResponse(file)
    return FileResponse(_FE_DIST / "index.html")
