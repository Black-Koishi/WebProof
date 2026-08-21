"""项目、测试、运行任务与运行报告的服务层。"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from datetime import datetime, timedelta
from typing import Optional

from backend.infra import db
from backend.services.run_executor import make_tc_snapshot, start_run_thread


class ConflictError(ValueError):
    """当前对象状态不允许执行该操作。"""


class ModelNotConfiguredError(ValueError):
    """Agent 模型尚未配置。"""


# 每个并发浏览器实例的保守内存预算（MB）与系统保留内存（MB）
PER_RUN_MEMORY_MB = 450
RESERVE_MEMORY_MB = 500
MAX_CONCURRENCY = 20


def _available_memory_mb() -> Optional[int]:
    """当前可用物理内存（MB）。失败返回 None（无法感知）。"""
    try:
        if sys.platform == "win32":
            class _MemStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = _MemStatus()
            stat.dwLength = ctypes.sizeof(_MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullAvailPhys / (1024 * 1024))
            return None
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * page_size / (1024 * 1024))
    except Exception:
        return None


def system_capacity() -> dict:
    """感知机器资源，给出建议最大并发度：可用内存扣除保留后 ÷ 单实例预算。"""
    avail = _available_memory_mb()
    if avail is None:
        return {"available_mb": None, "per_run_mb": PER_RUN_MEMORY_MB,
                "reserve_mb": RESERVE_MEMORY_MB, "max_concurrency": MAX_CONCURRENCY}
    usable = max(0, avail - RESERVE_MEMORY_MB)
    max_conc = max(1, min(MAX_CONCURRENCY, int(usable // PER_RUN_MEMORY_MB)))
    return {"available_mb": avail, "per_run_mb": PER_RUN_MEMORY_MB,
            "reserve_mb": RESERVE_MEMORY_MB, "max_concurrency": max_conc}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _loads(value, fallback):
    try:
        return json.loads(value) if value else fallback
    except Exception:
        return fallback


def _assertions(value) -> list[dict]:
    items = value if isinstance(value, list) else []
    allowed = {"url_contains", "text_visible", "element_visible"}
    out = []
    for item in items:
        kind = str(item.get("kind", ""))
        target = str(item.get("target", "")).strip()
        if kind not in allowed:
            raise ValueError(f"不支持的确定性校验类型: {kind}")
        if not target:
            raise ValueError("确定性校验的值不能为空")
        out.append({"kind": kind, "target": target})
    return out


def recover_interrupted_runs() -> int:
    """服务重启时回收已失去执行线程的 running/queued 记录。"""
    def _update(conn):
        now = _now()
        cur = conn.execute(
            "UPDATE runs SET status = 'error', phase = 'completed', finished_at = ?, "
            "fail_reason = '执行中断：服务重启，后台执行线程已终止', "
            "failure_code = 'GUARD_EXHAUSTED', "
            "judgment_json = '{\"status\":\"error\",\"failure_code\":\"GUARD_EXHAUSTED\","
            "\"reason\":\"执行中断：服务重启，后台执行线程已终止\"}' "
            "WHERE status = 'running'",
            (now,),
        )
        conn.execute(
            "UPDATE runs SET status = 'cancelled', phase = 'completed', finished_at = ?, "
            "fail_reason = '任务未开始：服务重启后原调度队列已失效' WHERE status = 'queued'",
            (now,),
        )
        conn.execute(
            "UPDATE test_batches SET status = 'cancelled', finished_at = ? "
            "WHERE status = 'running'",
            (now,),
        )
        return cur.rowcount
    return db.write(_update)


# ── Project ──────────────────────────────────────────
def create_project(name: str, base_url: str = "http://localhost:8000", description: str = "") -> dict:
    name = name.strip()
    if not name:
        raise ValueError("项目名称不能为空")
    def _insert(conn):
        cur = conn.execute(
            "INSERT INTO projects (name, description, base_url, created_at) VALUES (?, ?, ?, ?)",
            (name, description.strip(), base_url.strip(), _now()),
        )
        return cur.lastrowid
    pid = db.write(_insert)
    return get_project(pid)


def get_project(project_id: int) -> Optional[dict]:
    row = db.query(lambda conn: conn.execute(
        "SELECT * FROM projects WHERE id = ?", (project_id,)
    ).fetchone())
    return dict(row) if row is not None else None


def _project_summary(conn, row) -> dict:
    item = dict(row)
    active_cases = conn.execute(
        "SELECT id FROM test_cases WHERE project_id = ? AND archived_at IS NULL ORDER BY id",
        (item["id"],),
    ).fetchall()
    ids = [r["id"] for r in active_cases]
    statuses: list[str] = []
    for tid in ids:
        latest = conn.execute(
            "SELECT status FROM runs WHERE test_case_id = ? "
            "AND status NOT IN ('queued','running','cancelled') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        statuses.append(latest["status"] if latest else "untested")
    recent = conn.execute(
        "SELECT MAX(COALESCE(r.finished_at, r.started_at, r.created_at)) AS latest "
        "FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id WHERE tc.project_id = ?",
        (item["id"],),
    ).fetchone()["latest"]
    running_count = conn.execute(
        "SELECT COUNT(DISTINCT r.test_case_id) FROM runs r "
        "JOIN test_cases tc ON tc.id = r.test_case_id "
        "WHERE tc.project_id = ? AND r.status IN ('queued','running')",
        (item["id"],),
    ).fetchone()[0]
    item.update({
        "test_count": len(ids),
        "passed_count": statuses.count("passed"),
        "failed_count": statuses.count("failed"),
        "review_count": statuses.count("review"),
        "error_count": statuses.count("error"),
        "untested_count": statuses.count("untested"),
        "running_count": running_count,
        "latest_run_at": recent,
    })
    return item


def list_projects(scope: str = "active") -> list[dict]:
    if scope not in {"active", "archived", "all"}:
        raise ValueError("scope 必须为 active、archived 或 all")
    def _query(conn):
        sql = "SELECT * FROM projects"
        if scope == "active":
            sql += " WHERE archived_at IS NULL"
        elif scope == "archived":
            sql += " WHERE archived_at IS NOT NULL"
        sql += " ORDER BY created_at DESC, id DESC"
        return [_project_summary(conn, row) for row in conn.execute(sql).fetchall()]
    return db.query(_query)


def update_project(project_id: int, name: str, base_url: str, description: str = "") -> dict:
    if get_project(project_id) is None:
        raise ValueError(f"project {project_id} not found")
    if not name.strip():
        raise ValueError("项目名称不能为空")
    db.write(lambda conn: conn.execute(
        "UPDATE projects SET name = ?, description = ?, base_url = ? WHERE id = ?",
        (name.strip(), description.strip(), base_url.strip(), project_id),
    ))
    return get_project(project_id)


def _has_active_project_runs(conn, project_id: int, test_case_id: Optional[int] = None) -> bool:
    sql = (
        "SELECT 1 FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id "
        "WHERE tc.project_id = ? AND r.status IN ('queued','running')"
    )
    params: list = [project_id]
    if test_case_id is not None:
        sql += " AND tc.id = ?"
        params.append(test_case_id)
    sql += " LIMIT 1"
    return conn.execute(sql, params).fetchone() is not None


def archive_project(project_id: int) -> dict:
    def _write(conn):
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise ValueError(f"project {project_id} not found")
        if _has_active_project_runs(conn, project_id):
            raise ConflictError("项目仍有正在等待或执行的运行任务")
        conn.execute("UPDATE projects SET archived_at = ? WHERE id = ?", (_now(), project_id))
    db.write(_write)
    return get_project(project_id)


def restore_project(project_id: int) -> dict:
    if get_project(project_id) is None:
        raise ValueError(f"project {project_id} not found")
    db.write(lambda conn: conn.execute(
        "UPDATE projects SET archived_at = NULL WHERE id = ?", (project_id,)
    ))
    return get_project(project_id)


# ── Test Case ────────────────────────────────────────
def list_test_cases(project_id: Optional[int] = None, scope: str = "active") -> list[dict]:
    def _query(conn):
        sql = (
            "SELECT tc.id, tc.project_id, tc.name, tc.start_url, tc.goal, tc.max_steps, "
            "tc.timeout, tc.revision, tc.archived_at, p.name AS project_name, p.base_url "
            "FROM test_cases tc JOIN projects p ON p.id = tc.project_id"
        )
        conds: list[str] = []
        params: list = []
        if project_id is not None:
            conds.append("tc.project_id = ?")
            params.append(project_id)
        if scope == "active":
            conds.append("tc.archived_at IS NULL")
        elif scope == "archived":
            conds.append("tc.archived_at IS NOT NULL")
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY tc.id"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    return db.query(_query)


def create_test_case(project_id: int, name: str, start_url: str, goal: str,
                     assertions: Optional[list[dict]] = None, max_steps: int = 25,
                     timeout: int = 120) -> dict:
    project = get_project(project_id)
    if project is None:
        raise ValueError(f"project {project_id} not found")
    if project.get("archived_at"):
        raise ConflictError("已归档项目不能创建测试")
    checked = _assertions(assertions or [])
    now = _now()
    def _insert(conn):
        cur = conn.execute(
            "INSERT INTO test_cases (project_id, name, start_url, goal, assertions_json, "
            "max_steps, timeout, revision, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (project_id, name.strip(), start_url.strip(), goal.strip(),
             json.dumps(checked, ensure_ascii=False), max_steps, timeout, now),
        )
        tid = cur.lastrowid
        conn.execute(
            "INSERT INTO test_case_revisions (test_case_id, revision, name, start_url, goal, "
            "assertions_json, max_steps, timeout, created_at) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?)",
            (tid, name.strip(), start_url.strip(), goal.strip(),
             json.dumps(checked, ensure_ascii=False), max_steps, timeout, now),
        )
        return tid
    return get_test_case(db.write(_insert))


def get_test_case(test_case_id: int) -> Optional[dict]:
    def _query(conn):
        row = conn.execute(
            "SELECT tc.*, p.base_url, p.name AS project_name, p.archived_at AS project_archived_at "
            "FROM test_cases tc JOIN projects p ON p.id = tc.project_id WHERE tc.id = ?",
            (test_case_id,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["assertions"] = _loads(item.pop("assertions_json"), [])
        return item
    return db.query(_query)


def update_test_case(test_case_id: int, name: str, start_url: str, goal: str,
                     assertions: Optional[list[dict]] = None, max_steps: int = 25,
                     timeout: int = 120) -> dict:
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")
    if tc.get("archived_at"):
        raise ConflictError("已归档测试不能编辑")
    checked = _assertions(assertions or [])
    def _update(conn):
        conn.execute(
            "UPDATE test_cases SET name=?, start_url=?, goal=?, assertions_json=?, "
            "max_steps=?, timeout=?, revision=revision+1 WHERE id=?",
            (name.strip(), start_url.strip(), goal.strip(), json.dumps(checked, ensure_ascii=False),
             max_steps, timeout, test_case_id),
        )
        revision = conn.execute(
            "SELECT revision FROM test_cases WHERE id = ?", (test_case_id,)
        ).fetchone()["revision"]
        conn.execute(
            "INSERT INTO test_case_revisions (test_case_id, revision, name, start_url, goal, "
            "assertions_json, max_steps, timeout, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (test_case_id, revision, name.strip(), start_url.strip(), goal.strip(),
             json.dumps(checked, ensure_ascii=False), max_steps, timeout, _now()),
        )
    db.write(_update)
    return get_test_case(test_case_id)


def copy_test_case(test_case_id: int) -> dict:
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")
    if tc.get("archived_at") or tc.get("project_archived_at"):
        raise ConflictError("请先恢复项目和测试后再复制")
    return create_test_case(
        tc["project_id"], f"{tc['name']}（副本）", tc["start_url"], tc["goal"],
        tc["assertions"], tc["max_steps"], tc["timeout"],
    )


def archive_test_case(test_case_id: int) -> dict:
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")
    def _write(conn):
        if _has_active_project_runs(conn, tc["project_id"], test_case_id):
            raise ConflictError("测试仍有正在等待或执行的运行任务")
        conn.execute("UPDATE test_cases SET archived_at = ? WHERE id = ?", (_now(), test_case_id))
    db.write(_write)
    return get_test_case(test_case_id)


def restore_test_case(test_case_id: int) -> dict:
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")
    if tc.get("project_archived_at"):
        raise ConflictError("请先恢复所属项目")
    db.write(lambda conn: conn.execute(
        "UPDATE test_cases SET archived_at = NULL WHERE id = ?", (test_case_id,)
    ))
    return get_test_case(test_case_id)


def list_test_case_revisions(test_case_id: int) -> list[dict]:
    def _query(conn):
        rows = conn.execute(
            "SELECT id, revision, name, start_url, goal, assertions_json, max_steps, timeout, "
            "created_at FROM test_case_revisions WHERE test_case_id=? ORDER BY revision DESC",
            (test_case_id,),
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["assertions"] = _loads(item.pop("assertions_json"), [])
            out.append(item)
        return out
    return db.query(_query)


def get_project_overview(project_id: int, test_scope: str = "active") -> Optional[dict]:
    project = get_project(project_id)
    if project is None:
        return None
    def _query(conn):
        item = dict(project)
        cond = "tc.archived_at IS NULL" if test_scope == "active" else "tc.archived_at IS NOT NULL"
        rows = conn.execute(
            "SELECT tc.id, tc.name, tc.start_url, tc.goal, tc.timeout, tc.max_steps, tc.revision, "
            "tc.archived_at, tc.assertions_json, "
            "(SELECT status FROM runs WHERE test_case_id=tc.id ORDER BY id DESC LIMIT 1) latest_status, "
            "(SELECT id FROM runs WHERE test_case_id=tc.id ORDER BY id DESC LIMIT 1) latest_run_id, "
            "(SELECT started_at FROM runs WHERE test_case_id=tc.id ORDER BY id DESC LIMIT 1) latest_run_started_at, "
            "(SELECT COALESCE(finished_at,started_at,created_at) FROM runs WHERE test_case_id=tc.id "
            " ORDER BY id DESC LIMIT 1) latest_run_at "
            f"FROM test_cases tc WHERE tc.project_id=? AND {cond} ORDER BY tc.id",
            (project_id,),
        ).fetchall()
        tests = []
        for row in rows:
            test = dict(row)
            test["assertions"] = _loads(test.pop("assertions_json"), [])
            tests.append(test)
        statuses = [t["latest_status"] for t in tests]
        item.update({
            "test_cases": tests,
            "runs_total": len(tests),
            "runs_passed": statuses.count("passed"),
            "runs_failed": statuses.count("failed"),
            "runs_review": statuses.count("review"),
            "runs_error": statuses.count("error"),
            "latest_run_at": max((t["latest_run_at"] or "" for t in tests), default="") or None,
        })
        return item
    return db.query(_query)


# ── Run task creation and aggregation ───────────────
def _apply_override(tc: dict, config: Optional[dict]) -> dict:
    item = dict(tc)
    for key in ("timeout", "max_steps"):
        value = (config or {}).get(key)
        if value is not None:
            item[key] = int(value)
    return item


def create_run_task(project_id: int, name: str, test_items: list[dict], concurrency: int = 1,
                    description: str = "") -> dict:
    from backend.services.settings_service import is_agent_configured
    if not is_agent_configured():
        raise ModelNotConfiguredError("请先配置 Agent 模型")
    project = get_project(project_id)
    if project is None:
        raise ValueError(f"project {project_id} not found")
    if project.get("archived_at"):
        raise ConflictError("已归档项目不能发起运行")
    if not test_items:
        raise ValueError("至少选择一个测试")

    prepared: list[dict] = []
    seen: set[int] = set()
    for spec in test_items:
        tid = int(spec["test_case_id"])
        if tid in seen:
            continue
        seen.add(tid)
        tc = get_test_case(tid)
        if tc is None or tc["project_id"] != project_id:
            raise ValueError(f"test_case {tid} 不属于项目 {project_id}")
        if tc.get("archived_at"):
            raise ConflictError(f"测试“{tc['name']}”已归档")
        prepared.append(_apply_override(tc, spec))

    ids = [tc["id"] for tc in prepared]
    configs = {
        str(tc["id"]): {"timeout": tc["timeout"], "max_steps": tc["max_steps"]}
        for tc in prepared
    }
    task_name = name.strip() or (prepared[0]["name"] if len(prepared) == 1 else f"批量运行 {_now()}")
    now = _now()
    # 资源感知：按当前可用内存限制并发度上限（前端已限制，此处兜底防超配）
    cap = system_capacity()
    if cap["max_concurrency"] is not None and cap["max_concurrency"] < MAX_CONCURRENCY:
        concurrency = min(max(1, concurrency), cap["max_concurrency"])

    def _insert(conn):
        cur = conn.execute(
            "INSERT INTO test_batches (project_id,name,description,test_case_ids,concurrency,"
            "run_configs_json,status,created_at) VALUES (?,?,?,?,?,?,'running',?)",
            (project_id, task_name, description.strip(), json.dumps(ids), max(1, concurrency),
             json.dumps(configs, ensure_ascii=False), now),
        )
        batch_id = cur.lastrowid
        run_items: list[tuple[int, dict]] = []
        for tc in prepared:
            run_cur = conn.execute(
                "INSERT INTO runs (test_case_id,batch_id,status,phase,created_at,tc_snapshot_json) "
                "VALUES (?,?,'queued','queued',?,?)",
                (tc["id"], batch_id, now,
                 json.dumps(make_tc_snapshot(tc), ensure_ascii=False)),
            )
            run_items.append((run_cur.lastrowid, tc))
        return batch_id, run_items
    batch_id, run_items = db.write(_insert)

    from backend.services.batch_executor import start_batch
    start_batch(batch_id, run_items, max(1, concurrency))
    return {
        "ref": f"task-{batch_id}",
        "id": batch_id,
        "kind": "single" if len(run_items) == 1 else "batch",
        "name": task_name,
        "project_id": project_id,
        "status": "running",
        "run_ids": [rid for rid, _ in run_items],
        "primary_run_id": run_items[0][0] if len(run_items) == 1 else None,
    }


def create_batch(project_id: int, name: str, test_case_ids: list[int], concurrency: int = 1,
                 description: str = "", run_configs: Optional[dict] = None) -> dict:
    configs = run_configs or {}
    items = [
        {"test_case_id": tid, **(configs.get(str(tid)) or configs.get(tid) or {})}
        for tid in test_case_ids
    ]
    return create_run_task(project_id, name, items, concurrency, description)


def start_run(test_case_id: int, timeout: Optional[int] = None,
              max_steps: Optional[int] = None) -> dict:
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")
    spec = {"test_case_id": test_case_id}
    if timeout is not None:
        spec["timeout"] = timeout
    if max_steps is not None:
        spec["max_steps"] = max_steps
    task = create_run_task(tc["project_id"], tc["name"], [spec], 1, "")
    return {"id": task["primary_run_id"], "test_case_id": test_case_id,
            "status": "queued", "task_ref": task["ref"]}


def _duration_seconds(start: Optional[str], finish: Optional[str]) -> Optional[float]:
    if not start:
        return None
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(finish) if finish else datetime.now()
        return round((b - a).total_seconds(), 2)
    except Exception:
        return None


def _live_duration(status: str, start: Optional[str], stored: Optional[float] = None) -> Optional[float]:
    """运行中的任务实时计算已运行秒数（now − start），其余状态返回存储值。"""
    if status == "running":
        return _duration_seconds(start, None)
    return stored


def _task_from_batch(conn, row) -> dict:
    batch = dict(row)
    ids = _loads(batch.pop("test_case_ids"), [])
    batch["run_configs"] = _loads(batch.pop("run_configs_json"), {})
    runs = conn.execute(
        "SELECT id,test_case_id,status,phase,created_at,started_at,finished_at,duration,"
        "fail_reason,tc_snapshot_json FROM runs WHERE batch_id=? ORDER BY id",
        (batch["id"],),
    ).fetchall()
    children = []
    for run in runs:
        child = dict(run)
        child["duration"] = _live_duration(child["status"], child.get("started_at") or child.get("created_at"), child.get("duration"))
        snapshot = _loads(child.pop("tc_snapshot_json"), None)
        child["tc_snapshot"] = snapshot
        child["test_case_name"] = (snapshot or {}).get("name") or f"测试 #{child['test_case_id']}"
        child["goal"] = (snapshot or {}).get("goal", "")
        child["assertions"] = (snapshot or {}).get("assertions", [])
        children.append(child)
    statuses = [child["status"] for child in children]
    counts = {key: statuses.count(key) for key in (
        "queued", "running", "passed", "failed", "review", "error", "cancelled"
    )}
    kind = "single" if len(ids) == 1 else "batch"
    display_id = (
        f"R-{children[0]['id']}" if kind == "single" and children else f"B-{batch['id']}"
    )
    return {
        **batch,
        "ref": f"task-{batch['id']}",
        "display_id": display_id,
        "kind": kind,
        "test_count": len(ids),
        "done_count": sum(1 for s in statuses if s not in ("queued", "running")),
        "result_counts": counts,
        "duration": _duration_seconds(batch.get("created_at"), batch.get("finished_at")),
        "runs": children,
    }


def _filter_run_tasks(items: list[dict], status: Optional[str] = None,
                      q: Optional[str] = None, kind: Optional[str] = None) -> list[dict]:
    if status:
        if status == "attention":
            items = [item for item in items if item["status"] in ("failed", "partial", "review", "error")]
        elif status == "completed":
            items = [item for item in items if item["status"] not in ("queued", "running")]
        else:
            items = [item for item in items if item["status"] == status]
    if kind in ("single", "batch"):
        items = [item for item in items if item["kind"] == kind]
    needle = (q or "").strip().lower()
    if needle:
        items = [
            item for item in items
            if needle in f"{item.get('name', '')} {item.get('project_name', '')}".lower()
        ]
    return items


def list_run_tasks(project_id: Optional[int] = None, status: Optional[str] = None,
                   q: Optional[str] = None, kind: Optional[str] = None) -> list[dict]:
    def _query(conn):
        sql = (
            "SELECT b.*,p.name AS project_name,p.archived_at AS project_archived_at "
            "FROM test_batches b LEFT JOIN projects p ON p.id=b.project_id"
        )
        params: list = []
        if project_id is not None:
            sql += " WHERE b.project_id=?"
            params.append(project_id)
        batches = [_task_from_batch(conn, row) for row in conn.execute(sql, params).fetchall()]

        legacy_sql = (
            "SELECT r.*,tc.project_id,tc.name current_test_name,p.name project_name,"
            "p.archived_at project_archived_at FROM runs r "
            "LEFT JOIN test_cases tc ON tc.id=r.test_case_id "
            "LEFT JOIN projects p ON p.id=tc.project_id WHERE r.batch_id IS NULL"
        )
        legacy_params: list = []
        if project_id is not None:
            legacy_sql += " AND tc.project_id=?"
            legacy_params.append(project_id)
        legacy = []
        for row in conn.execute(legacy_sql, legacy_params).fetchall():
            run = dict(row)
            snapshot = _loads(run.get("tc_snapshot_json"), None)
            name = (snapshot or {}).get("name") or run.get("current_test_name") or f"测试 #{run['test_case_id']}"
            counts = {key: int(run["status"] == key) for key in (
                "queued", "running", "passed", "failed", "review", "error", "cancelled"
            )}
            legacy.append({
                "ref": f"run-{run['id']}", "id": run["id"], "display_id": f"R-{run['id']}",
                "kind": "single", "name": name, "description": "", "project_id": run.get("project_id"),
                "project_name": run.get("project_name") or (snapshot or {}).get("project_name", ""),
                "project_archived_at": run.get("project_archived_at"), "test_count": 1,
                "done_count": 0 if run["status"] in ("queued", "running") else 1,
                "status": run["status"], "created_at": run.get("created_at") or run.get("started_at"),
                "finished_at": run.get("finished_at"),
                "duration": _live_duration(run["status"], run.get("started_at") or run.get("created_at"), run.get("duration")),
                "result_counts": counts, "runs": [],
            })
        items = batches + legacy
        items = _filter_run_tasks(items, status=status, q=q, kind=kind)
        items.sort(key=lambda x: (x.get("created_at") or "", x.get("id") or 0), reverse=True)
        return items
    return db.query(_query)


def list_run_tasks_page(project_id: Optional[int] = None, status: Optional[str] = None,
                        q: Optional[str] = None, kind: Optional[str] = None, page: int = 1,
                        page_size: int = 20) -> dict:
    """返回运行中心分页数据，同时保留不受当前筛选影响的顶部汇总。"""
    page = max(1, int(page))
    page_size = min(100, max(1, int(page_size)))
    all_items = list_run_tasks(project_id=project_id)
    today = datetime.now().strftime("%Y-%m-%d")
    summary = {
        "total": len(all_items),
        "running": sum(item["status"] in ("queued", "running") for item in all_items),
        "attention": sum(item["status"] in ("failed", "partial", "review", "error") for item in all_items),
        "today": sum(str(item.get("created_at") or "").startswith(today) for item in all_items),
    }
    filtered = _filter_run_tasks(all_items, status=status, q=q, kind=kind)
    total = len(filtered)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    return {
        "items": filtered[start:start + page_size],
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": pages,
        "summary": summary,
    }


def get_run_task(ref: str) -> Optional[dict]:
    if ref.startswith("task-"):
        try:
            bid = int(ref.removeprefix("task-"))
        except ValueError:
            return None
        return get_batch(bid)
    if ref.startswith("run-"):
        try:
            rid = int(ref.removeprefix("run-"))
        except ValueError:
            return None
        run = get_run(rid)
        if run is None:
            return None
        counts = {key: int(run["status"] == key) for key in (
            "queued", "running", "passed", "failed", "review", "error", "cancelled"
        )}
        return {
            "ref": ref, "id": rid, "display_id": f"R-{rid}", "kind": "single",
            "name": run.get("test_case_name") or f"测试 #{run['test_case_id']}",
            "description": "", "project_id": run.get("project_id"),
            "project_name": run.get("project_name", ""), "test_count": 1,
            "done_count": 0 if run["status"] in ("queued", "running") else 1,
            "status": run["status"], "created_at": run.get("created_at") or run.get("started_at"),
            "finished_at": run.get("finished_at"),
            "duration": _live_duration(run["status"], run.get("started_at") or run.get("created_at"), run.get("duration")),
            "result_counts": counts, "runs": [{
                "id": run["id"], "test_case_id": run["test_case_id"],
                "test_case_name": run.get("test_case_name"), "goal": run.get("goal", ""),
                "status": run["status"], "phase": run.get("phase"),
                "started_at": run.get("started_at"), "finished_at": run.get("finished_at"),
                "duration": _live_duration(run["status"], run.get("started_at") or run.get("created_at"), run.get("duration")), "fail_reason": run.get("fail_reason", ""),
                "tc_snapshot": run.get("tc_snapshot"),
                "assertions": (run.get("tc_snapshot") or {}).get("assertions", []),
            }],
        }
    return None


def get_run_task_page(ref: str, page: int = 1, page_size: int = 20,
                      status: Optional[str] = None) -> Optional[dict]:
    """返回任务元数据及一页子执行；未使用此接口的旧调用仍获得完整列表。"""
    task = get_run_task(ref)
    if task is None:
        return None
    page = max(1, int(page))
    page_size = min(100, max(1, int(page_size)))
    runs = task.get("runs", [])
    if status and status != "all":
        runs = [run for run in runs if run.get("status") == status]
    total = len(runs)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    return {
        **task,
        "runs": runs[start:start + page_size],
        "runs_page": page,
        "runs_page_size": page_size,
        "runs_total": total,
        "runs_pages": pages,
    }


def cancel_task(ref: str) -> bool:
    if ref.startswith("task-"):
        return cancel_batch(int(ref.removeprefix("task-")))
    if ref.startswith("run-"):
        rid = int(ref.removeprefix("run-"))
        row = db.query(lambda conn: conn.execute(
            "SELECT batch_id,status FROM runs WHERE id=?", (rid,)
        ).fetchone())
        if row is None or row["status"] not in ("queued", "running"):
            return False
        if row["batch_id"]:
            return cancel_batch(row["batch_id"])
        # 旧的独立运行没有可控的 cancel_event；标记取消后执行线程最终写回时
        # WHERE/状态保护由 API 场景保证仅用于遗留数据。
        db.write(lambda conn: conn.execute(
            "UPDATE runs SET status='cancelled',phase='completed',finished_at=? WHERE id=?",
            (_now(), rid),
        ))
        return True
    return False


# ── Run detail / review ─────────────────────────────
def get_run(run_id: int) -> Optional[dict]:
    def _query(conn):
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["duration"] = _live_duration(item.get("status"), item.get("started_at") or item.get("created_at"), item.get("duration"))
        item["metrics"] = _loads(item.pop("metrics_json"), {})
        item["screenshots"] = _loads(item.pop("screenshots_json"), [])
        item["tc_snapshot"] = _loads(item.pop("tc_snapshot_json"), None)
        item["judgment"] = _loads(item.pop("judgment_json", None), {})
        item["oracle"] = _loads(item.pop("oracle_json", None), {})
        item["failure_code"] = item.get("failure_code") or ""
        raw = _loads(item.pop("assertions_json"), [])
        if isinstance(raw, dict):
            item["assertions"] = {
                "deterministic": raw.get("deterministic", []),
                "agent": raw.get("agent") or {},
            }
        else:
            item["assertions"] = {
                "deterministic": [x for x in raw if isinstance(x, dict) and "ok" in x],
                "agent": {},
            }
        current = conn.execute(
            "SELECT tc.name,tc.goal,tc.project_id,p.name project_name FROM test_cases tc "
            "LEFT JOIN projects p ON p.id=tc.project_id WHERE tc.id=?",
            (item["test_case_id"],),
        ).fetchone()
        snap = item["tc_snapshot"] or {}
        item["test_case_name"] = snap.get("name") or (current["name"] if current else None)
        item["goal"] = snap.get("goal") or (current["goal"] if current else "")
        item["project_id"] = snap.get("project_id") or (current["project_id"] if current else None)
        item["project_name"] = snap.get("project_name") or (current["project_name"] if current else "")
        item["task_ref"] = f"task-{item['batch_id']}" if item.get("batch_id") else f"run-{item['id']}"
        steps = []
        for step_row in conn.execute(
            "SELECT seq,action,element_id,target_element_id,observation_id,action_data_json,"
            "text,url,status,reason,screenshot_path,state_json FROM run_steps "
            "WHERE run_id=? ORDER BY seq",
            (run_id,),
        ).fetchall():
            step = dict(step_row)
            step["action_data"] = _loads(step.pop("action_data_json"), {})
            step["semantic"] = _loads(step.pop("state_json"), {})
            steps.append(step)
        item["steps"] = steps
        recovery = []
        for index, step in enumerate(steps):
            if step["status"] == "retried":
                nxt = next((x for x in steps[index + 1:] if x["status"] == "ok"), None)
                recovery.append({"seq": step["seq"], "reason": step["reason"],
                                 "recovered_action": nxt["action"] if nxt else None})
        item["recovery"] = recovery
        review = conn.execute(
            "SELECT original_status,verdict,note,reviewed_at FROM run_reviews "
            "WHERE run_id=? ORDER BY id DESC LIMIT 1", (run_id,),
        ).fetchone()
        item["manual_review"] = dict(review) if review else None
        item["fail_reason"] = item.get("fail_reason") or ""
        return item
    return db.query(_query)


def list_runs(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
              status: Optional[str] = None, batch_id: Optional[int] = None,
              q: Optional[str] = None) -> list[dict]:
    def _query(conn):
        sql = (
            "SELECT r.id,r.test_case_id,r.batch_id,r.status,r.phase,r.created_at,r.started_at,"
            "r.finished_at,r.duration,r.metrics_json,r.fail_reason,r.failure_code,r.tc_snapshot_json,"
            "tc.name current_test_name,tc.goal current_goal,tc.project_id,p.name current_project_name "
            "FROM runs r LEFT JOIN test_cases tc ON tc.id=r.test_case_id "
            "LEFT JOIN projects p ON p.id=tc.project_id"
        )
        conds: list[str] = []
        params: list = []
        if test_case_id is not None:
            conds.append("r.test_case_id=?"); params.append(test_case_id)
        if project_id is not None:
            conds.append("tc.project_id=?"); params.append(project_id)
        if status is not None:
            conds.append("r.status=?"); params.append(status)
        if batch_id is not None:
            conds.append("r.batch_id=?"); params.append(batch_id)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY r.id DESC"
        out = []
        for row in conn.execute(sql, params).fetchall():
            item = dict(row)
            item["duration"] = _live_duration(item["status"], item.get("started_at") or item.get("created_at"), item.get("duration"))
            snapshot = _loads(item.pop("tc_snapshot_json"), None) or {}
            item["metrics"] = _loads(item.pop("metrics_json"), {})
            item["test_case_name"] = snapshot.get("name") or item.pop("current_test_name")
            item["goal"] = snapshot.get("goal") or item.pop("current_goal")
            item["project_name"] = snapshot.get("project_name") or item.pop("current_project_name")
            item["project_id"] = snapshot.get("project_id") or item.pop("project_id")
            if q and q.lower() not in f"{item['test_case_name']} {item['project_name']}".lower():
                continue
            out.append(item)
        return out
    return db.query(_query)


def list_runs_page(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
                   status: Optional[str] = None, batch_id: Optional[int] = None,
                   q: Optional[str] = None, page: int = 1,
                   page_size: int = 20) -> dict:
    """分页返回运行记录；未携带分页参数的旧接口仍返回完整列表。"""
    page = max(1, int(page))
    page_size = min(100, max(1, int(page_size)))
    items = list_runs(test_case_id, project_id, status, batch_id, q)
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    return {
        "items": items[start:start + page_size],
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": pages,
        "latest": items[0] if items else None,
    }


def review_run(run_id: int, verdict: str, note: str = "") -> dict:
    if verdict not in {"passed", "failed"}:
        raise ValueError("人工复核结果必须为 passed 或 failed")
    def _write(conn):
        row = conn.execute("SELECT status,batch_id FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise ValueError(f"run {run_id} not found")
        if row["status"] != "review":
            raise ConflictError("只有待复核运行可以人工结案")
        conn.execute(
            "INSERT INTO run_reviews (run_id,original_status,verdict,note,reviewed_at) "
            "VALUES (?,'review',?,?,?)", (run_id, verdict, note.strip(), _now()),
        )
        conn.execute("UPDATE runs SET status=? WHERE id=?", (verdict, run_id))
        return row["batch_id"]
    batch_id = db.write(_write)
    if batch_id:
        from backend.services.batch_executor import recompute_batch_status
        recompute_batch_status(batch_id)
    return get_run(run_id)


# ── Batch compatibility ─────────────────────────────
def list_batches(project_id: Optional[int] = None) -> list[dict]:
    return [task for task in list_run_tasks(project_id=project_id) if task["ref"].startswith("task-")]


def get_batch(batch_id: int) -> Optional[dict]:
    def _query(conn):
        row = conn.execute(
            "SELECT b.*,p.name project_name,p.archived_at project_archived_at "
            "FROM test_batches b LEFT JOIN projects p ON p.id=b.project_id WHERE b.id=?",
            (batch_id,),
        ).fetchone()
        return _task_from_batch(conn, row) if row else None
    return db.query(_query)


def cancel_batch(batch_id: int) -> bool:
    from backend.services.batch_executor import cancel_batch as _cancel
    return _cancel(batch_id)


# ── Dashboard ────────────────────────────────────────
def get_global_stats() -> dict:
    def _query(conn):
        one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]
        rows = conn.execute(
            "SELECT status,COUNT(*) n FROM runs WHERE status NOT IN ('queued','running','cancelled') "
            "GROUP BY status"
        ).fetchall()
        return {
            "projects": one("SELECT COUNT(*) FROM projects WHERE archived_at IS NULL"),
            "test_cases": one("SELECT COUNT(*) FROM test_cases WHERE archived_at IS NULL"),
            "batches": one("SELECT COUNT(*) FROM test_batches"),
            "runs": one("SELECT COUNT(*) FROM runs"),
            "running_batches": one("SELECT COUNT(*) FROM test_batches WHERE status='running'"),
            "running_runs": one("SELECT COUNT(*) FROM runs WHERE status='running'"),
            "case_status": {row["status"]: row["n"] for row in rows},
        }
    return db.query(_query)


def get_dashboard(period: str = "7d") -> dict:
    hours = {"24h": 24, "7d": 24 * 7, "30d": 24 * 30}
    if period not in hours:
        raise ValueError("period 必须为 24h、7d 或 30d")
    cutoff = (datetime.now() - timedelta(hours=hours[period])).strftime("%Y-%m-%d %H:%M:%S")
    def _query(conn):
        result_rows = conn.execute(
            "SELECT status,COUNT(*) n FROM runs WHERE finished_at>=? "
            "AND status IN ('passed','failed','review','error') GROUP BY status",
            (cutoff,),
        ).fetchall()
        results = {"passed": 0, "failed": 0, "review": 0, "error": 0}
        for row in result_rows:
            results[row["status"]] = row["n"]
        completed = sum(results.values())
        task_count = conn.execute(
            "SELECT COUNT(*) FROM test_batches WHERE created_at>=?", (cutoff,)
        ).fetchone()[0] + conn.execute(
            "SELECT COUNT(*) FROM runs WHERE batch_id IS NULL AND COALESCE(created_at,started_at)>=?",
            (cutoff,),
        ).fetchone()[0]
        attention = list_runs()
        attention = [r for r in attention if r["status"] in ("failed", "review", "error")][:5]
        recent = list_run_tasks()[:6]
        active = [task for task in list_run_tasks() if task["status"] == "running"][:5]
        return {
            "period": period,
            "task_count": task_count,
            "completed_test_count": completed,
            "results": {
                **results,
                "pass_rate": round(results["passed"] / completed * 100, 1) if completed else None,
            },
            "active_tasks": active,
            "attention": attention,
            "recent_tasks": recent,
        }
    return db.query(_query)
