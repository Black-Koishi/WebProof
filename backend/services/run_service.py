"""Run 服务层：Project / Test Case / Run 的 CRUD + 后台执行（MVP runtime）。

复用项目一分层：路由只做参数校验与 HTTP，业务在 services。
MVP runtime（设计文档 §8）：后台线程 + 轮询 status，不引 Celery/Redis；
进程挂掉 Run 丢失可接受。执行时每次 run 创建独立 BrowserAdapter。
"""
import json
from datetime import datetime
from typing import Optional

from backend.infra import db
from backend.services.run_executor import make_tc_snapshot, start_run_thread


def recover_interrupted_runs() -> int:
    """启动时回收僵尸 run：本进程启动时仍处于 running 的 run 必然是上个进程
    被杀时留下的执行中断（后台线程随进程死亡，无人更新状态）——标记为 error，
    避免「执行中」状态永久悬挂。返回回收数量。"""
    def _update(conn):
        """把 running 状态的 run 与批次标记中断（调度线程随进程死亡）。"""
        cur = conn.execute(
            "UPDATE runs SET status = 'error', finished_at = ?, "
            "fail_reason = '执行中断：服务重启，后台执行线程已终止' "
            "WHERE status = 'running'",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
        )
        # 批次同理：running 的批次（调度线程随进程死亡）→ cancelled
        conn.execute(
            "UPDATE test_batches SET status = 'cancelled', finished_at = ? "
            "WHERE status = 'running'",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
        )
        return cur.rowcount
    return db.write(_update)


# ── Project ──────────────────────────────────────────
def create_project(name: str, base_url: str = "http://localhost:8000", description: str = "") -> dict:
    """创建项目（name + description + base_url），返回带 id 的字典。"""
    def _insert(conn):
        """写入一行并返回自增 id（created_at 存本地时间，与批次/runs 一致）。"""
        cur = conn.execute(
            "INSERT INTO projects (name, description, base_url, created_at) VALUES (?, ?, ?, ?)",
            (name, description, base_url, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return cur.lastrowid
    pid = db.write(_insert)
    return {"id": pid, "name": name, "description": description, "base_url": base_url}


def list_projects() -> list[dict]:
    """列出所有项目（按创建时间从晚到早，最新在前）。"""
    def _query(conn):
        """在连接上执行查询并返回结果。"""
        return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY created_at DESC, id DESC")]
    return db.query(_query)


# ── Test Case ────────────────────────────────────────
def list_test_cases() -> list[dict]:
    """列出所有测试用例（不含 assertions 明细）。"""
    def _query(conn):
        """查询全部测试用例并返回列表。"""
        rows = conn.execute(
            "SELECT id, project_id, name, start_url, goal, max_steps, timeout "
            "FROM test_cases ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]
    return db.query(_query)


def create_test_case(
    project_id: int,
    name: str,
    start_url: str,
    goal: str,
    assertions: Optional[list[dict]] = None,
    max_steps: int = 25,
    timeout: int = 120,
) -> dict:
    """创建测试用例（goal/start_url/断言/护栏参数），返回带 id 的字典。"""
    def _insert(conn):
        """写入测试用例（revision=1）+ 首条版本记录，返回自增 id。"""
        cur = conn.execute(
            "INSERT INTO test_cases (project_id, name, start_url, goal, assertions_json, "
            "max_steps, timeout, revision) VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
            (project_id, name, start_url, goal,
             json.dumps(assertions or [], ensure_ascii=False),
             max_steps, timeout),
        )
        tid = cur.lastrowid
        conn.execute(
            "INSERT INTO test_case_revisions (test_case_id, revision, name, start_url, goal, "
            "assertions_json, max_steps, timeout, created_at) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?)",
            (tid, name, start_url, goal,
             json.dumps(assertions or [], ensure_ascii=False), max_steps, timeout,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return tid
    tid = db.write(_insert)
    return {"id": tid, "project_id": project_id, "name": name, "start_url": start_url,
            "goal": goal, "assertions": assertions or [], "max_steps": max_steps,
            "timeout": timeout, "revision": 1}


def get_test_case(test_case_id: int) -> Optional[dict]:
    """读取单个测试用例（含 base_url 与解析后的 assertions）。"""
    def _query(conn):
        """查询单个测试用例（连表取 base_url）并解析 assertions。"""
        row = conn.execute(
            "SELECT tc.*, p.base_url AS base_url "
            "FROM test_cases tc JOIN projects p ON p.id = tc.project_id "
            "WHERE tc.id = ?",
            (test_case_id,),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["assertions"] = json.loads(d.pop("assertions_json") or "[]")
        return d
    return db.query(_query)


def update_test_case(
    test_case_id: int,
    name: str,
    start_url: str,
    goal: str,
    assertions: Optional[list[dict]] = None,
    max_steps: int = 25,
    timeout: int = 120,
) -> dict:
    """编辑测试用例：更新当前定义并自动产生新版本（revision+1）。

    原则：修改只影响未来运行——历史 Run 各自保存运行时的配置快照（不可变）。
    """
    if get_test_case(test_case_id) is None:
        raise ValueError(f"test_case {test_case_id} not found")

    def _update(conn):
        """更新当前定义（revision+1）并追加版本历史。"""
        conn.execute(
            "UPDATE test_cases SET name = ?, start_url = ?, goal = ?, assertions_json = ?, "
            "max_steps = ?, timeout = ?, revision = revision + 1 WHERE id = ?",
            (name, start_url, goal, json.dumps(assertions or [], ensure_ascii=False),
             max_steps, timeout, test_case_id),
        )
        new_rev = conn.execute(
            "SELECT revision FROM test_cases WHERE id = ?", (test_case_id,)
        ).fetchone()["revision"]
        conn.execute(
            "INSERT INTO test_case_revisions (test_case_id, revision, name, start_url, goal, "
            "assertions_json, max_steps, timeout, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (test_case_id, new_rev, name, start_url, goal,
             json.dumps(assertions or [], ensure_ascii=False), max_steps, timeout,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return new_rev
    rev = db.write(_update)
    return {"id": test_case_id, "revision": rev, "name": name, "start_url": start_url,
            "goal": goal, "assertions": assertions or [], "max_steps": max_steps, "timeout": timeout}


def list_test_case_revisions(test_case_id: int) -> list[dict]:
    """测试用例的版本历史（倒序，最新在前）。"""
    def _query(conn):
        rows = conn.execute(
            "SELECT id, revision, name, start_url, goal, assertions_json, max_steps, timeout, created_at "
            "FROM test_case_revisions WHERE test_case_id = ? ORDER BY revision DESC",
            (test_case_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["assertions"] = json.loads(d.pop("assertions_json") or "[]")
            out.append(d)
        return out
    return db.query(_query)


# ── Run ──────────────────────────────────────────────
def start_run(test_case_id: int) -> dict:
    """创建 run（running）并启动后台线程执行；返回 run 摘要。"""
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")

    def _insert(conn):
        """写入 run 一行（running 状态，含配置快照）并返回自增 id。"""
        cur = conn.execute(
            "INSERT INTO runs (test_case_id, status, started_at, tc_snapshot_json) "
            "VALUES (?, 'running', ?, ?)",
            (test_case_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             json.dumps(make_tc_snapshot(tc), ensure_ascii=False)),
        )
        return cur.lastrowid
    run_id = db.write(_insert)

    start_run_thread(run_id, tc)
    return {"id": run_id, "test_case_id": test_case_id, "status": "running"}


def get_run(run_id: int) -> Optional[dict]:
    """Run 详情：run 元数据 + 全部 steps（Run Detail 页即报告页）。"""
    def _query(conn):
        """查询 run 详情（元数据 + 全部 steps + recovery 推导）。"""
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
        d["fail_reason"] = d.get("fail_reason") or ""
        d["screenshots"] = json.loads(d.pop("screenshots_json") or "[]")
        # 运行时配置快照（历史事实）：展示当时跑的是什么配置
        d["tc_snapshot"] = json.loads(d.pop("tc_snapshot_json") or "null")
        # assertions 归一化：running 时为空（NULL→[]）、旧格式为数组、新格式为
        # {"deterministic": [...], "agent": {...}} —— 统一成新结构，避免前端崩溃
        raw_assertions = json.loads(d.pop("assertions_json") or "[]")
        if isinstance(raw_assertions, dict):
            d["assertions"] = {
                "deterministic": raw_assertions.get("deterministic", []),
                "agent": raw_assertions.get("agent") or {},
            }
        else:
            det = [x for x in raw_assertions if isinstance(x, dict) and "ok" in x]
            d["assertions"] = {"deterministic": det, "agent": {}}
        steps = []
        for r in conn.execute(
            "SELECT seq, action, element_id, target_element_id, text, url, status, reason, "
            "screenshot_path, state_json "
            "FROM run_steps WHERE run_id = ? ORDER BY seq", (run_id,)):
            s = dict(r)
            try:
                s["semantic"] = json.loads(s.pop("state_json") or "{}")
            except Exception:
                s["semantic"] = {}
            steps.append(s)
        d["steps"] = steps
        # recovery 段落（PRD §6）：从 retried 步骤推导「哪步失败 → 怎么恢复」
        recovery = []
        steps = d["steps"]
        for i, s in enumerate(steps):
            if s["status"] == "retried":
                nxt = next((x for x in steps[i + 1:] if x["status"] == "ok"), None)
                recovery.append({
                    "seq": s["seq"],
                    "reason": s["reason"],
                    "recovered_action": nxt["action"] if nxt else None,
                })
        d["recovery"] = recovery
        return d
    return db.query(_query)


def list_runs(
    test_case_id: Optional[int] = None,
    project_id: Optional[int] = None,
    status: Optional[str] = None,
    batch_id: Optional[int] = None,
    q: Optional[str] = None,
) -> list[dict]:
    """Run 列表（倒序）：可选按 test_case / 项目 / 状态 / 批次 / 用例名搜索过滤。"""
    def _query(conn):
        """查询 run 列表（倒序，多条件过滤）。"""
        sql = (
            "SELECT r.id, r.test_case_id, r.batch_id, r.status, r.started_at, r.finished_at, "
            "r.duration, r.metrics_json, r.fail_reason, tc.name AS test_case_name, "
            "tc.goal AS goal, p.name AS project_name "
            "FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id "
            "JOIN projects p ON p.id = tc.project_id "
        )
        conds: list[str] = []
        params: list = []
        if test_case_id is not None:
            conds.append("r.test_case_id = ?")
            params.append(test_case_id)
        if project_id is not None:
            conds.append("p.id = ?")
            params.append(project_id)
        if status is not None:
            conds.append("r.status = ?")
            params.append(status)
        if batch_id is not None:
            conds.append("r.batch_id = ?")
            params.append(batch_id)
        if q:
            conds.append("tc.name LIKE ?")
            params.append(f"%{q}%")
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY r.id DESC"
        rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
            out.append(d)
        return out
    return db.query(_query)


def get_global_stats() -> dict:
    """全局统计：项目/用例/批次/run 计数 + 运行中 + 用例最终状态分布。"""
    def _query(conn):
        one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]
        n_projects = one("SELECT COUNT(*) FROM projects")
        n_cases = one("SELECT COUNT(*) FROM test_cases")
        n_batches = one("SELECT COUNT(*) FROM test_batches")
        n_runs = one("SELECT COUNT(*) FROM runs")
        running_batches = one("SELECT COUNT(*) FROM test_batches WHERE status = 'running'")
        running_runs = one("SELECT COUNT(*) FROM runs WHERE status = 'running'")
        # 用例最终状态分布（最近一次 run；没跑过 = untested）
        rows = conn.execute(
            "SELECT COALESCE((SELECT status FROM runs WHERE test_case_id = tc.id "
            "  ORDER BY id DESC LIMIT 1), 'untested') AS latest, COUNT(*) AS n "
            "FROM test_cases tc GROUP BY latest"
        ).fetchall()
        case_status = {r["latest"]: r["n"] for r in rows}
        return {
            "projects": n_projects,
            "test_cases": n_cases,
            "batches": n_batches,
            "runs": n_runs,
            "running_batches": running_batches,
            "running_runs": running_runs,
            "case_status": case_status,
        }
    return db.query(_query)


def get_project_overview(project_id: int) -> Optional[dict]:
    """项目概览（PRD 首页/项目页）：base_url + test cases（带最近 run 状态）+ 统计。"""
    def _query(conn):
        """查询项目概览（base_url + test cases 最新状态 + 通过统计）。"""
        p = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if p is None:
            return None
        d = dict(p)
        tcs = conn.execute(
            "SELECT tc.id, tc.name, tc.start_url, tc.goal, tc.timeout, tc.max_steps, "
            "(SELECT status FROM runs WHERE test_case_id = tc.id ORDER BY id DESC LIMIT 1) "
            "AS latest_status "
            "FROM test_cases tc WHERE tc.project_id = ? ORDER BY tc.id",
            (project_id,),
        ).fetchall()
        d["test_cases"] = [dict(r) for r in tcs]
        # 通过率按「每个测试用例的最终状态」算（最近一次 run），
        # 而不是按全部 run 记录统计（同一用例的多次 run 会重复计数）
        stats = conn.execute(
            "SELECT "
            "COUNT(*) AS total, "
            "SUM(CASE WHEN latest = 'passed' THEN 1 ELSE 0 END) AS passed, "
            "SUM(CASE WHEN latest = 'failed' THEN 1 ELSE 0 END) AS failed, "
            "SUM(CASE WHEN latest = 'review' THEN 1 ELSE 0 END) AS review, "
            "SUM(CASE WHEN latest = 'error' THEN 1 ELSE 0 END) AS error "
            "FROM (SELECT (SELECT status FROM runs WHERE test_case_id = tc.id "
            "              ORDER BY id DESC LIMIT 1) AS latest "
            "      FROM test_cases tc WHERE tc.project_id = ?)",
            (project_id,),
        ).fetchone()
        d["runs_total"] = stats["total"] or 0
        d["runs_passed"] = stats["passed"] or 0
        d["runs_failed"] = stats["failed"] or 0
        d["runs_review"] = stats["review"] or 0
        return d
    return db.query(_query)


# ── Batch ────────────────────────────────────────────
def create_batch(
    project_id: int,
    name: str,
    test_case_ids: list[int],
    concurrency: int = 1,
    description: str = "",
    run_configs: Optional[dict] = None,
) -> dict:
    """创建批次（项目内选中用例）并启动并行调度；用例必须都属于该项目（不跨项目）。

    run_configs：逐用例执行配置覆盖 {"tc_id": {"timeout": 300, "max_steps": 30}}，
    只影响本批次该用例的 run 快照，不改 Test Case 默认值；未覆盖的用默认。
    """
    tcs = []
    for tid in test_case_ids:
        tc = get_test_case(tid)
        if tc is None:
            raise ValueError(f"test_case {tid} not found")
        if tc["project_id"] != project_id:
            raise ValueError(f"test_case {tid} 不属于项目 {project_id}，测试不能跨项目")
        tcs.append(tc)
    if not tcs:
        raise ValueError("批次至少需要一个测试用例")

    run_configs = run_configs or {}
    for key in run_configs:
        if int(key) not in test_case_ids:
            raise ValueError(f"run_configs 中的用例 {key} 不在本批次选中列表内")

    def _insert(conn):
        cur = conn.execute(
            "INSERT INTO test_batches (project_id, name, description, test_case_ids, "
            "concurrency, run_configs_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, name, description,
             json.dumps(test_case_ids, ensure_ascii=False), concurrency,
             json.dumps(run_configs, ensure_ascii=False),
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")),  # 本地时间（与 runs.started_at 一致）
        )
        return cur.lastrowid
    bid = db.write(_insert)

    from backend.services.batch_executor import start_batch
    start_batch(bid, tcs, concurrency, run_configs=run_configs)
    return {"id": bid, "project_id": project_id, "name": name, "status": "running"}


def list_batches(project_id: Optional[int] = None) -> list[dict]:
    """批次列表（倒序，可选按项目过滤）。"""
    def _query(conn):
        sql = ("SELECT b.*, p.name AS project_name FROM test_batches b "
               "JOIN projects p ON p.id = b.project_id")
        params: tuple = ()
        if project_id is not None:
            sql += " WHERE b.project_id = ?"
            params = (project_id,)
        sql += " ORDER BY b.id DESC"
        rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["test_case_ids"] = json.loads(d.pop("test_case_ids") or "[]")
            out.append(d)
        return out
    return db.query(_query)


def get_batch(batch_id: int) -> Optional[dict]:
    """批次详情：批次元数据 + 子 runs（用例名/状态/耗时）。"""
    def _query(conn):
        row = conn.execute(
            "SELECT b.*, p.name AS project_name FROM test_batches b "
            "JOIN projects p ON p.id = b.project_id WHERE b.id = ?",
            (batch_id,),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["test_case_ids"] = json.loads(d.pop("test_case_ids") or "[]")
        d["run_configs"] = json.loads(d.pop("run_configs_json") or "{}")
        runs = conn.execute(
            "SELECT r.id, r.test_case_id, r.status, r.started_at, r.finished_at, r.duration, "
            "r.fail_reason, tc.name AS test_case_name "
            "FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id "
            "WHERE r.batch_id = ? ORDER BY r.id",
            (batch_id,),
        ).fetchall()
        d["runs"] = [dict(r) for r in runs]
        return d
    return db.query(_query)


def cancel_batch(batch_id: int) -> bool:
    """取消批次：立即中断 running 的 run（置 error），pending 不再派发。"""
    from backend.services.batch_executor import cancel_batch as _cancel
    return _cancel(batch_id)
