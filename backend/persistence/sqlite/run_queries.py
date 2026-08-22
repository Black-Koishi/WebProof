"""运行中心、运行任务和测试执行详情的 SQLite 只读投影。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from backend.persistence.sqlite import database

RESULT_STATUSES = ("queued", "running", "passed", "failed", "review", "error", "cancelled")

# ── 投影辅助 ────────────────────────────────────────

def _loads(value, fallback):
    """容错解析新旧记录中的 JSON 字段。

    Args:
        value: 需要校验、转换或保存的值。
        fallback: 缺少有效数据时使用的默认值。

    Returns:
        解析后的 JSON 数据；解析失败时返回给定默认值。
    """
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


def _duration_seconds(start: Optional[str], finish: Optional[str]) -> Optional[float]:
    """计算已完成或仍在运行记录的持续秒数。

    Args:
        start: 测试执行开始时间。
        finish: 执行结束时要保存的结果字段。

    Returns:
        处理结果；没有可用结果时返回 `None`。
    """
    if not start:
        return None
    try:
        started = datetime.fromisoformat(start)
        ended = datetime.fromisoformat(finish) if finish else datetime.now()
        return round((ended - started).total_seconds(), 2)
    except (TypeError, ValueError):
        return None


def _live_duration(status: str, start: Optional[str], stored: Optional[float] = None):
    """运行中使用实时耗时，终态使用已持久化耗时。

    Args:
        status: 测试执行当前状态。
        start: 测试执行开始时间。
        stored: 数据库中已经保存的配置。

    Returns:
        运行耗时秒数；无法计算时返回 `None`。
    """
    return _duration_seconds(start, None) if status == "running" else stored


def _task_from_batch(conn, row) -> dict:
    """把历史 test_batches 行投影为统一 Run Task。

    Args:
        conn: 当前 SQLite 数据库连接。
        row: 数据库返回的当前行。

    Returns:
        处理得到的结构化数据。
    """
    task = dict(row)
    test_case_ids = _loads(task.pop("test_case_ids"), [])
    task["run_configs"] = _loads(task.pop("run_configs_json"), {})
    rows = conn.execute(
        "SELECT id,test_case_id,status,phase,created_at,started_at,finished_at,duration,"
        "fail_reason,tc_snapshot_json FROM runs WHERE batch_id=? ORDER BY id",
        (task["id"],),
    ).fetchall()
    children = []
    for row in rows:
        child = dict(row)
        child["duration"] = _live_duration(
            child["status"], child.get("started_at") or child.get("created_at"),
            child.get("duration"),
        )
        snapshot = _loads(child.pop("tc_snapshot_json"), None)
        child["tc_snapshot"] = snapshot
        child["test_case_name"] = (snapshot or {}).get("name") or f"测试 #{child['test_case_id']}"
        child["goal"] = (snapshot or {}).get("goal", "")
        child["assertions"] = (snapshot or {}).get("assertions", [])
        children.append(child)
    statuses = [child["status"] for child in children]
    counts = {status: statuses.count(status) for status in RESULT_STATUSES}
    kind = "single" if len(test_case_ids) == 1 else "batch"
    display_id = f"R-{children[0]['id']}" if kind == "single" and children else f"B-{task['id']}"
    return {
        **task,
        "ref": f"task-{task['id']}",
        "display_id": display_id,
        "kind": kind,
        "test_count": len(test_case_ids),
        "done_count": sum(status not in ("queued", "running") for status in statuses),
        "result_counts": counts,
        "duration": _duration_seconds(task.get("created_at"), task.get("finished_at")),
        "runs": children,
    }


def _filter_tasks(items: list[dict], status: Optional[str] = None,
                  q: Optional[str] = None, kind: Optional[str] = None) -> list[dict]:
    """应用运行中心支持的状态、类型和关键词过滤。

    Args:
        items: 需要聚合、转换或持久化的数据项。
        status: 运行状态或查询使用的状态筛选值。
        q: 用于名称等字段的搜索关键词。
        kind: 配置、校验或模型能力的类型。

    Returns:
        处理得到的结构化数据列表。
    """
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


# ── 运行任务查询 ────────────────────────────────────

def list_tasks(project_id: Optional[int] = None, status: Optional[str] = None,
               q: Optional[str] = None, kind: Optional[str] = None) -> list[dict]:
    """统一读取新任务及没有 batch_id 的历史单次执行。

    Args:
        project_id: 项目 ID。
        status: 运行状态或查询使用的状态筛选值。
        q: 用于名称等字段的搜索关键词。
        kind: 配置、校验或模型能力的类型。

    Returns:
        处理得到的结构化数据列表。
    """
    def _query(conn):
        """在同一连接内合并两种历史存储形态。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        sql = (
            "SELECT b.*,p.name AS project_name,p.archived_at AS project_archived_at "
            "FROM test_batches b LEFT JOIN projects p ON p.id=b.project_id"
        )
        params: list = []
        if project_id is not None:
            sql += " WHERE b.project_id=?"
            params.append(project_id)
        tasks = [_task_from_batch(conn, row) for row in conn.execute(sql, params).fetchall()]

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
        for row in conn.execute(legacy_sql, legacy_params).fetchall():
            run = dict(row)
            snapshot = _loads(run.get("tc_snapshot_json"), None)
            name = (snapshot or {}).get("name") or run.get("current_test_name") or f"测试 #{run['test_case_id']}"
            counts = {value: int(run["status"] == value) for value in RESULT_STATUSES}
            tasks.append({
                "ref": f"run-{run['id']}", "id": run["id"], "display_id": f"R-{run['id']}",
                "kind": "single", "name": name, "description": "",
                "project_id": run.get("project_id"),
                "project_name": run.get("project_name") or (snapshot or {}).get("project_name", ""),
                "project_archived_at": run.get("project_archived_at"), "test_count": 1,
                "done_count": 0 if run["status"] in ("queued", "running") else 1,
                "status": run["status"],
                "created_at": run.get("created_at") or run.get("started_at"),
                "finished_at": run.get("finished_at"),
                "duration": _live_duration(
                    run["status"], run.get("started_at") or run.get("created_at"),
                    run.get("duration"),
                ),
                "result_counts": counts, "runs": [],
            })
        tasks = _filter_tasks(tasks, status=status, q=q, kind=kind)
        tasks.sort(key=lambda item: (item.get("created_at") or "", item.get("id") or 0), reverse=True)
        return tasks
    return database.query(_query)


def list_tasks_page(project_id: Optional[int] = None, status: Optional[str] = None,
                    q: Optional[str] = None, kind: Optional[str] = None,
                    page: int = 1, page_size: int = 20) -> dict:
    """返回运行中心分页结果及不受筛选影响的顶部摘要。

    Args:
        project_id: 项目 ID。
        status: 运行状态或查询使用的状态筛选值。
        q: 用于名称等字段的搜索关键词。
        kind: 配置、校验或模型能力的类型。
        page: 从 1 开始的页码。
        page_size: 每页返回的记录数。

    Returns:
        处理得到的结构化数据。
    """
    page = max(1, int(page))
    page_size = min(100, max(1, int(page_size)))
    all_items = list_tasks(project_id=project_id)
    today = datetime.now().strftime("%Y-%m-%d")
    summary = {
        "total": len(all_items),
        "running": sum(item["status"] in ("queued", "running") for item in all_items),
        "attention": sum(item["status"] in ("failed", "partial", "review", "error") for item in all_items),
        "today": sum(str(item.get("created_at") or "").startswith(today) for item in all_items),
    }
    filtered = _filter_tasks(all_items, status=status, q=q, kind=kind)
    total = len(filtered)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    return {
        "items": filtered[start:start + page_size], "page": page,
        "page_size": page_size, "total": total, "pages": pages, "summary": summary,
    }


def get_task(ref: str) -> Optional[dict]:
    """按 task-N 或历史 run-N 引用读取统一任务详情。

    Args:
        ref: 运行任务或数据对象的稳定引用。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    if ref.startswith("task-"):
        try:
            return get_batch(int(ref.removeprefix("task-")))
        except ValueError:
            return None
    if not ref.startswith("run-"):
        return None
    try:
        run_id = int(ref.removeprefix("run-"))
    except ValueError:
        return None
    run = get_run(run_id)
    if run is None:
        return None
    counts = {status: int(run["status"] == status) for status in RESULT_STATUSES}
    return {
        "ref": ref, "id": run_id, "display_id": f"R-{run_id}", "kind": "single",
        "name": run.get("test_case_name") or f"测试 #{run['test_case_id']}",
        "description": "", "project_id": run.get("project_id"),
        "project_name": run.get("project_name", ""), "test_count": 1,
        "done_count": 0 if run["status"] in ("queued", "running") else 1,
        "status": run["status"], "created_at": run.get("created_at") or run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "duration": _live_duration(
            run["status"], run.get("started_at") or run.get("created_at"), run.get("duration"),
        ),
        "result_counts": counts,
        "runs": [{
            "id": run["id"], "test_case_id": run["test_case_id"],
            "test_case_name": run.get("test_case_name"), "goal": run.get("goal", ""),
            "status": run["status"], "phase": run.get("phase"),
            "started_at": run.get("started_at"), "finished_at": run.get("finished_at"),
            "duration": _live_duration(
                run["status"], run.get("started_at") or run.get("created_at"), run.get("duration"),
            ),
            "fail_reason": run.get("fail_reason", ""), "tc_snapshot": run.get("tc_snapshot"),
            "assertions": (run.get("tc_snapshot") or {}).get("assertions", []),
        }],
    }


def get_task_page(ref: str, page: int = 1, page_size: int = 20,
                  status: Optional[str] = None) -> Optional[dict]:
    """分页返回任务下的子执行，并可按结果状态过滤。

    Args:
        ref: 运行任务或数据对象的稳定引用。
        page: 从 1 开始的页码。
        page_size: 每页返回的记录数。
        status: 运行状态或查询使用的状态筛选值。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    task = get_task(ref)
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
        **task, "runs": runs[start:start + page_size], "runs_page": page,
        "runs_page_size": page_size, "runs_total": total, "runs_pages": pages,
    }


# ── 测试执行查询 ────────────────────────────────────

def get_run(run_id: int) -> Optional[dict]:
    """读取执行详情，并兼容解析旧裁决与断言数据格式。

    Args:
        run_id: 测试执行 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    def _query(conn):
        """组装执行、测试快照、步骤、恢复记录和人工复核。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["duration"] = _live_duration(
            item.get("status"), item.get("started_at") or item.get("created_at"),
            item.get("duration"),
        )
        item["metrics"] = _loads(item.pop("metrics_json"), {})
        item["screenshots"] = _loads(item.pop("screenshots_json"), [])
        item["tc_snapshot"] = _loads(item.pop("tc_snapshot_json"), None)
        item["judgment"] = _loads(item.pop("judgment_json", None), {})
        item["oracle"] = _loads(item.pop("oracle_json", None), {})
        item["failure_code"] = item.get("failure_code") or ""
        raw_assertions = _loads(item.pop("assertions_json"), [])
        if isinstance(raw_assertions, dict):
            item["assertions"] = {
                "deterministic": raw_assertions.get("deterministic", []),
                "agent": raw_assertions.get("agent") or {},
            }
        else:
            item["assertions"] = {
                "deterministic": [
                    value for value in raw_assertions
                    if isinstance(value, dict) and "ok" in value
                ],
                "agent": {},
            }
        current = conn.execute(
            "SELECT tc.name,tc.goal,tc.project_id,p.name project_name FROM test_cases tc "
            "LEFT JOIN projects p ON p.id=tc.project_id WHERE tc.id=?",
            (item["test_case_id"],),
        ).fetchone()
        snapshot = item["tc_snapshot"] or {}
        item["test_case_name"] = snapshot.get("name") or (current["name"] if current else None)
        item["goal"] = snapshot.get("goal") or (current["goal"] if current else "")
        item["project_id"] = snapshot.get("project_id") or (current["project_id"] if current else None)
        item["project_name"] = snapshot.get("project_name") or (current["project_name"] if current else "")
        item["task_ref"] = f"task-{item['batch_id']}" if item.get("batch_id") else f"run-{item['id']}"
        steps = []
        for step_row in conn.execute(
            "SELECT seq,action,element_id,target_element_id,observation_id,action_data_json,"
            "text,url,status,reason,screenshot_path,state_json FROM run_steps "
            "WHERE run_id=? ORDER BY seq", (run_id,),
        ).fetchall():
            step = dict(step_row)
            step["action_data"] = _loads(step.pop("action_data_json"), {})
            step["semantic"] = _loads(step.pop("state_json"), {})
            steps.append(step)
        item["steps"] = steps
        item["recovery"] = [
            {
                "seq": step["seq"], "reason": step["reason"],
                "recovered_action": next(
                    (candidate["action"] for candidate in steps[index + 1:]
                     if candidate["status"] == "ok"), None,
                ),
            }
            for index, step in enumerate(steps) if step["status"] == "retried"
        ]
        review = conn.execute(
            "SELECT original_status,verdict,note,reviewed_at FROM run_reviews "
            "WHERE run_id=? ORDER BY id DESC LIMIT 1", (run_id,),
        ).fetchone()
        item["manual_review"] = dict(review) if review else None
        item["fail_reason"] = item.get("fail_reason") or ""
        return item
    return database.query(_query)


def list_runs(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
              status: Optional[str] = None, batch_id: Optional[int] = None,
              q: Optional[str] = None) -> list[dict]:
    """按多个可选条件返回测试执行摘要。

    Args:
        test_case_id: 测试用例 ID。
        project_id: 项目 ID。
        status: 运行状态或查询使用的状态筛选值。
        batch_id: 运行任务的历史数字 ID。
        q: 用于名称等字段的搜索关键词。

    Returns:
        处理得到的结构化数据列表。
    """
    def _query(conn):
        """动态构建过滤 SQL，并优先使用不可变运行快照。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        sql = (
            "SELECT r.id,r.test_case_id,r.batch_id,r.status,r.phase,r.created_at,r.started_at,"
            "r.finished_at,r.duration,r.metrics_json,r.fail_reason,r.failure_code,r.tc_snapshot_json,"
            "tc.name current_test_name,tc.goal current_goal,tc.project_id,p.name current_project_name "
            "FROM runs r LEFT JOIN test_cases tc ON tc.id=r.test_case_id "
            "LEFT JOIN projects p ON p.id=tc.project_id"
        )
        conditions: list[str] = []
        params: list = []
        if test_case_id is not None:
            conditions.append("r.test_case_id=?"); params.append(test_case_id)
        if project_id is not None:
            conditions.append("tc.project_id=?"); params.append(project_id)
        if status is not None:
            conditions.append("r.status=?"); params.append(status)
        if batch_id is not None:
            conditions.append("r.batch_id=?"); params.append(batch_id)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY r.id DESC"
        result = []
        for row in conn.execute(sql, params).fetchall():
            item = dict(row)
            item["duration"] = _live_duration(
                item["status"], item.get("started_at") or item.get("created_at"),
                item.get("duration"),
            )
            snapshot = _loads(item.pop("tc_snapshot_json"), None) or {}
            item["metrics"] = _loads(item.pop("metrics_json"), {})
            item["test_case_name"] = snapshot.get("name") or item.pop("current_test_name")
            item["goal"] = snapshot.get("goal") or item.pop("current_goal")
            item["project_name"] = snapshot.get("project_name") or item.pop("current_project_name")
            item["project_id"] = snapshot.get("project_id") or item.pop("project_id")
            if q and q.lower() not in f"{item['test_case_name']} {item['project_name']}".lower():
                continue
            result.append(item)
        return result
    return database.query(_query)


def list_runs_page(test_case_id: Optional[int] = None, project_id: Optional[int] = None,
                   status: Optional[str] = None, batch_id: Optional[int] = None,
                   q: Optional[str] = None, page: int = 1, page_size: int = 20) -> dict:
    """在执行摘要结果上应用兼容分页结构。

    Args:
        test_case_id: 测试用例 ID。
        project_id: 项目 ID。
        status: 运行状态或查询使用的状态筛选值。
        batch_id: 运行任务的历史数字 ID。
        q: 用于名称等字段的搜索关键词。
        page: 从 1 开始的页码。
        page_size: 每页返回的记录数。

    Returns:
        处理得到的结构化数据。
    """
    page = max(1, int(page))
    page_size = min(100, max(1, int(page_size)))
    items = list_runs(test_case_id, project_id, status, batch_id, q)
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    return {
        "items": items[start:start + page_size], "page": page, "page_size": page_size,
        "total": total, "pages": pages, "latest": items[0] if items else None,
    }


# ── 批量视图查询 ────────────────────────────────────

def list_batches(project_id: Optional[int] = None) -> list[dict]:
    """为旧 API 返回物理任务记录。

    Args:
        project_id: 项目 ID。

    Returns:
        处理得到的结构化数据列表。
    """
    return [task for task in list_tasks(project_id=project_id) if task["ref"].startswith("task-")]


def get_batch(batch_id: int) -> Optional[dict]:
    """按旧批量主键读取并转换为统一任务投影。

    Args:
        batch_id: 运行任务的历史数字 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    def _query(conn):
        """关联项目后复用统一任务转换。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        row = conn.execute(
            "SELECT b.*,p.name project_name,p.archived_at project_archived_at "
            "FROM test_batches b LEFT JOIN projects p ON p.id=b.project_id WHERE b.id=?",
            (batch_id,),
        ).fetchone()
        return _task_from_batch(conn, row) if row else None
    return database.query(_query)
