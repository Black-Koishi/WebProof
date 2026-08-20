"""Run 服务层：Project / Test Case / Run 的 CRUD + 后台执行（MVP runtime）。

复用项目一分层：路由只做参数校验与 HTTP，业务在 services。
MVP runtime（设计文档 §8）：后台线程 + 轮询 status，不引 Celery/Redis；
进程挂掉 Run 丢失可接受。执行时每次 run 创建独立 BrowserAdapter。
"""
import json
from datetime import datetime
from typing import Optional

from backend.infra import db
from backend.services.run_executor import start_run_thread


def recover_interrupted_runs() -> int:
    """启动时回收僵尸 run：本进程启动时仍处于 running 的 run 必然是上个进程
    被杀时留下的执行中断（后台线程随进程死亡，无人更新状态）——标记为 error，
    避免「执行中」状态永久悬挂。返回回收数量。"""
    def _update(conn):
        """把 running 状态的 run 批量标记为 error，返回影响行数。"""
        cur = conn.execute(
            "UPDATE runs SET status = 'error', finished_at = ?, "
            "fail_reason = '执行中断：服务重启，后台执行线程已终止' "
            "WHERE status = 'running'",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
        )
        return cur.rowcount
    return db.write(_update)


# ── Project ──────────────────────────────────────────
def create_project(name: str, base_url: str = "http://localhost:8000", description: str = "") -> dict:
    """创建项目（name + description + base_url），返回带 id 的字典。"""
    def _insert(conn):
        """写入一行并返回自增 id。"""
        cur = conn.execute("INSERT INTO projects (name, description, base_url) VALUES (?, ?, ?)",
                           (name, description, base_url))
        return cur.lastrowid
    pid = db.write(_insert)
    return {"id": pid, "name": name, "description": description, "base_url": base_url}


def list_projects() -> list[dict]:
    """列出所有项目。"""
    def _query(conn):
        """在连接上执行查询并返回结果。"""
        return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY id")]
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
        """写入测试用例一行并返回自增 id。"""
        cur = conn.execute(
            "INSERT INTO test_cases (project_id, name, start_url, goal, assertions_json, max_steps, timeout) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, name, start_url, goal,
             json.dumps(assertions or [], ensure_ascii=False),
             max_steps, timeout),
        )
        return cur.lastrowid
    tid = db.write(_insert)
    return {"id": tid, "project_id": project_id, "name": name, "start_url": start_url,
            "goal": goal, "assertions": assertions or [], "max_steps": max_steps, "timeout": timeout}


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


# ── Run ──────────────────────────────────────────────
def start_run(test_case_id: int) -> dict:
    """创建 run（running）并启动后台线程执行；返回 run 摘要。"""
    tc = get_test_case(test_case_id)
    if tc is None:
        raise ValueError(f"test_case {test_case_id} not found")

    def _insert(conn):
        """写入 run 一行（running 状态）并返回自增 id。"""
        cur = conn.execute(
            "INSERT INTO runs (test_case_id, status, started_at) VALUES (?, 'running', ?)",
            (test_case_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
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


def list_runs(test_case_id: Optional[int] = None) -> list[dict]:
    """Run 列表（倒序）：id / status / test_case 名 / duration / metrics。"""
    def _query(conn):
        """查询 run 列表（倒序，可选按 test_case 过滤）。"""
        sql = (
            "SELECT r.id, r.test_case_id, r.status, r.started_at, r.finished_at, r.duration, "
            "r.metrics_json, r.fail_reason, tc.name AS test_case_name, tc.goal AS goal, "
            "p.name AS project_name "
            "FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id "
            "JOIN projects p ON p.id = tc.project_id "
        )
        params: tuple = ()
        if test_case_id is not None:
            sql += " WHERE r.test_case_id = ? "
            params = (test_case_id,)
        sql += " ORDER BY r.id DESC"
        rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
            out.append(d)
        return out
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
            "SELECT tc.id, tc.name, tc.start_url, tc.goal, "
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
            "SUM(CASE WHEN (SELECT status FROM runs WHERE test_case_id = tc.id "
            "              ORDER BY id DESC LIMIT 1) = 'passed' THEN 1 ELSE 0 END) AS passed "
            "FROM test_cases tc WHERE tc.project_id = ?",
            (project_id,),
        ).fetchone()
        d["runs_total"] = stats["total"] or 0
        d["runs_passed"] = stats["passed"] or 0
        return d
    return db.query(_query)
