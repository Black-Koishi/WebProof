"""Run 服务层：Project / Test Case / Run 的 CRUD + 后台执行（MVP runtime）。

复用项目一分层：路由只做参数校验与 HTTP，业务在 services。
MVP runtime（设计文档 §8）：后台线程 + 轮询 status，不引 Celery/Redis；
进程挂掉 Run 丢失可接受。执行时每次 run 创建独立 BrowserAdapter。
"""
import json
import threading
import time
from datetime import datetime
from typing import Optional

from backend import db
from backend.browser_adapter import BrowserAdapter
from backend.contracts import Assertion
from backend.rules import make_decide
from backend.runtime import QARuntime

_running_runs: dict[int, threading.Thread] = {}


# ── Project ──────────────────────────────────────────
def create_project(name: str, base_url: str = "http://localhost:8000") -> dict:
    def _insert(conn):
        cur = conn.execute("INSERT INTO projects (name, base_url) VALUES (?, ?)", (name, base_url))
        return cur.lastrowid
    pid = db.write(_insert)
    return {"id": pid, "name": name, "base_url": base_url}


def list_projects() -> list[dict]:
    def _query(conn):
        return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY id")]
    return db.query(_query)


# ── Test Case ────────────────────────────────────────
def list_test_cases() -> list[dict]:
    def _query(conn):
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
    def _insert(conn):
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
    def _query(conn):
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
        cur = conn.execute(
            "INSERT INTO runs (test_case_id, status, started_at) VALUES (?, 'running', ?)",
            (test_case_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return cur.lastrowid
    run_id = db.write(_insert)

    t = threading.Thread(target=_execute_run, args=(run_id, tc), daemon=True)
    _running_runs[run_id] = t
    t.start()
    return {"id": run_id, "test_case_id": test_case_id, "status": "running"}


def _execute_run(run_id: int, tc: dict) -> None:
    """后台执行：QARuntime 跑测试目标，逐步落库 run_steps（含每步截图）。"""
    assertions = [Assertion(**a) for a in tc["assertions"]]
    # 被测网站地址来自 Project（PRD：用户给出网站地址），任意网站可测
    base_url = tc.get("base_url") or "http://localhost:8000"
    adapter = BrowserAdapter(headless=True, base_url=base_url)
    try:
        runtime = QARuntime(
            adapter=adapter,
            decide_fn=make_decide(use_llm=True),  # LLM 优先，失败回退规则 stub
            max_steps=tc["max_steps"],
            timeout_seconds=tc["timeout"],
            step_screenshots=True,          # 每步截图（Artifacts）
            screenshot_dir="screenshots",
            screenshot_prefix=f"run_{run_id}",
        )
        state = runtime.run(
            goal=tc["goal"],
            assertions=assertions,
            start_url=tc["start_url"],
        )

        # 成功现场截图（失败/触顶时 runtime 已存 run_fail_*.png）
        if state.test_status == "passed":
            from pathlib import Path
            Path("screenshots").mkdir(exist_ok=True)
            shot = f"screenshots/run_{run_id}_final.png"
            adapter.screenshot(shot)
            state.screenshots.append(shot)

        def _persist(conn):
            # run_steps 逐步写入（ok/retried/error 全部落库，含每步截图）
            for s in state.action_history:
                conn.execute(
                    "INSERT INTO run_steps (run_id, seq, action, element_id, text, url, status, "
                    "reason, screenshot_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, s.seq, s.action, s.element_id, s.text, s.url, s.status, s.reason,
                     s.screenshot_path or ""),
                )
            metrics = {"actions": state.steps_taken, "llm_calls": state.llm_calls,
                       "retries": state.retry_count}
            conn.execute(
                "UPDATE runs SET status = ?, finished_at = ?, duration = ?, metrics_json = ?, "
                "fail_reason = ?, screenshots_json = ?, assertions_json = ? WHERE id = ?",
                (state.test_status,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 round(state.elapsed, 2),
                 json.dumps(metrics),
                 state.fail_reason or "",
                 json.dumps(state.screenshots),
                 json.dumps({
                     "deterministic": [
                         {"kind": a.kind, "target": a.target, "ok": ok}
                         for a, ok in state.assertion_results
                     ],
                     "semantic": state.semantic_results,
                 }, ensure_ascii=False),
                 run_id),
            )
        db.write(_persist)
    except Exception as e:
        # 线程内未捕获异常 → run 置 error 并记录原因
        def _mark_error(conn):
            conn.execute(
                "UPDATE runs SET status = 'error', finished_at = ?, fail_reason = ? WHERE id = ?",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), f"{type(e).__name__}: {e}", run_id),
            )
        db.write(_mark_error)
    finally:
        adapter.close()
        _running_runs.pop(run_id, None)


def get_run(run_id: int) -> Optional[dict]:
    """Run 详情：run 元数据 + 全部 steps（Run Detail 页即报告页）。"""
    def _query(conn):
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
        d["fail_reason"] = d.get("fail_reason") or ""
        d["screenshots"] = json.loads(d.pop("screenshots_json") or "[]")
        d["assertions"] = json.loads(d.pop("assertions_json") or "[]")
        d["steps"] = [dict(r) for r in conn.execute(
            "SELECT seq, action, element_id, text, url, status, reason, screenshot_path "
            "FROM run_steps WHERE run_id = ? ORDER BY seq", (run_id,))]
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
        sql = (
            "SELECT r.id, r.test_case_id, r.status, r.started_at, r.finished_at, r.duration, "
            "r.metrics_json, r.fail_reason, tc.name AS test_case_name "
            "FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id "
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
        stats = conn.execute(
            "SELECT "
            "COUNT(*) AS total, "
            "SUM(CASE WHEN status = 'passed' THEN 1 ELSE 0 END) AS passed "
            "FROM runs WHERE test_case_id IN (SELECT id FROM test_cases WHERE project_id = ?)",
            (project_id,),
        ).fetchone()
        d["runs_total"] = stats["total"] or 0
        d["runs_passed"] = stats["passed"] or 0
        return d
    return db.query(_query)
