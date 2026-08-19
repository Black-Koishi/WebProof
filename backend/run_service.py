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


def recover_interrupted_runs() -> int:
    """启动时回收僵尸 run：本进程启动时仍处于 running 的 run 必然是上个进程
    被杀时留下的执行中断（后台线程随进程死亡，无人更新状态）——标记为 error，
    避免「执行中」状态永久悬挂。返回回收数量。"""
    def _update(conn):
        cur = conn.execute(
            "UPDATE runs SET status = 'error', finished_at = ?, "
            "fail_reason = '执行中断：服务重启，后台执行线程已终止' "
            "WHERE status = 'running'",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
        )
        return cur.rowcount
    return db.write(_update)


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
    """后台执行：QARuntime 跑测试目标；每步经 on_step 实时落库（前端实时可见）。"""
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
            on_step=_make_step_persister(run_id),  # 实时落库：轨迹/语义状态逐步可见
        )
        state = runtime.run(
            goal=tc["goal"],
            assertions=assertions,
            start_url=tc["start_url"],
        )

        # 最终现场截图：无论 PASS/FAIL/REVIEW 都留证（语义 FAIL 也需要失败现场）
        from pathlib import Path
        Path("screenshots").mkdir(exist_ok=True)
        final_shot = f"screenshots/run_{run_id}_final.png"
        try:
            adapter.screenshot(final_shot)
            state.screenshots.append(final_shot)
        except Exception:
            pass

        def _persist(conn):
            # 只更新 runs 元数据（steps 已由 on_step 实时落库）
            metrics = {"actions": state.steps_taken, "llm_calls": state.llm_calls,
                       "retries": state.retry_count}
            # 证据引用解析：把引用的真实内容（元素文本/URL/标题）附带落库，供前端展示
            refs = []
            for r in state.agent_evidence_refs:
                entry = dict(r)
                oid = r.get("observation_id")
                if isinstance(oid, int) and 1 <= oid <= len(state.observations):
                    snap = state.observations[oid - 1]
                    stype = r.get("source_type")
                    if stype == "element":
                        el = next((e for e in snap.elements
                                   if e.index == r.get("source_id")), None)
                        entry["resolved"] = el.text if el else None
                    elif stype == "url":
                        entry["resolved"] = snap.url
                    elif stype == "title":
                        entry["resolved"] = snap.title
                    elif stype == "body":
                        info = snap.page_info or {}
                        entry["resolved"] = (
                            f"正文 {info.get('text_len', 0)} 字符"
                            + (f"，delta {info.get('delta', {}).get('text_delta', 0)}"
                               if info.get("delta") else "")
                        )
                refs.append(entry)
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
                     "agent": {
                         "verdict": state.agent_verdict,
                         "evidence": state.agent_evidence,
                         "evidence_refs": refs,
                         "visual_verdict": state.visual_verdict,
                         "plan_progress": [p.model_dump() for p in state.plan_progress],
                         "replans": state.replans,
                     },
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


def _make_step_persister(run_id: int):
    """on_step 回调：每步实时 INSERT run_steps（含语义状态）+ 刷新 runs 指标。

    这样前端 2s 轮询时能逐步看到：执行轨迹、每步的「当前判断」与子目标进展。
    """
    def persist(step, state) -> None:
        def _write(conn):
            conn.execute(
                "INSERT INTO run_steps (run_id, seq, action, element_id, target_element_id, "
                "text, url, status, reason, screenshot_path, state_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, step.seq, step.action, step.element_id, step.target_element_id,
                 step.text, step.url, step.status, step.reason, step.screenshot_path or "",
                 json.dumps({
                     "state_summary": step.state_summary,
                     "plan_progress": [p.model_dump() for p in step.plan_progress],
                     "verdict": step.verdict,
                     "dialogs": step.dialogs,
                 }, ensure_ascii=False)),
            )
            conn.execute(
                "UPDATE runs SET metrics_json = ? WHERE id = ?",
                (json.dumps({
                    # finish 是收尾步，不计入 actions
                    "actions": state.steps_taken + (
                        0 if step.action == "finish" else (1 if step.status == "ok" else 0)
                    ),
                    "llm_calls": state.llm_calls,
                    "retries": state.retry_count,
                }), run_id),
            )
        db.write(_write)
    return persist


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
