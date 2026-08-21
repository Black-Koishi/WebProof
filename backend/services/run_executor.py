"""后台执行层（从 run_service.py 抽出）：QARuntime 跑测试目标 + 每步实时落库。

run_service.py 只负责 CRUD + 触发；执行细节（BrowserAdapter / QARuntime / 落库）
独立成模块，职责分离。
"""
import json
import threading
from datetime import datetime
from pathlib import Path

from backend.infra import db
from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Assertion
from backend.reasoning.rules import make_decide
from backend.services.runtime import QARuntime

_running_runs: dict[int, threading.Thread] = {}


def start_run_thread(run_id: int, tc: dict, cancel_event=None) -> threading.Thread:
    """创建 run 后启动后台执行线程（登记到 _running_runs，daemon 随进程退出）。"""
    t = threading.Thread(target=execute_run, args=(run_id, tc, cancel_event), daemon=True)
    _running_runs[run_id] = t
    t.start()
    return t


def execute_run(run_id: int, tc: dict, cancel_event: "threading.Event | None" = None) -> None:
    """后台执行：QARuntime 跑测试目标；每步经 on_step 实时落库（前端实时可见）。

    cancel_event：任务取消事件——触发时护栏立即中断，run 置 cancelled。
    """
    assertions = [Assertion(**a) for a in tc["assertions"]]
    # 被测网站地址来自 Project（PRD：用户给出网站地址），任意网站可测
    base_url = tc.get("base_url") or "http://localhost:8000"
    adapter = None
    try:
        if cancel_event is not None and cancel_event.is_set():
            db.write(lambda conn: conn.execute(
                "UPDATE runs SET status = 'cancelled', phase = 'completed', finished_at = ? "
                "WHERE id = ? AND status = 'queued'",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), run_id),
            ))
            return
        started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        db.write(lambda conn: conn.execute(
            "UPDATE runs SET status = 'running', phase = 'opening', started_at = ? "
            "WHERE id = ? AND status IN ('queued', 'running')",
            (started, run_id),
        ))
        adapter = BrowserAdapter(headless=True, base_url=base_url)
        runtime = QARuntime(
            adapter=adapter,
            decide_fn=make_decide(use_llm=True, fallback_rule=False, browser_adapter=adapter),
            max_steps=tc["max_steps"],
            timeout_seconds=tc["timeout"],
            step_screenshots=True,          # 每步截图（Artifacts）
            screenshot_dir="screenshots",
            screenshot_prefix=f"run_{run_id}",
            on_step=make_step_persister(run_id),  # 实时落库：轨迹/语义状态逐步可见
            cancel_check=(lambda: cancel_event.is_set()) if cancel_event else None,
            on_phase=make_phase_persister(run_id),
        )
        state = runtime.run(
            goal=tc["goal"],
            assertions=assertions,
            start_url=tc["start_url"],
        )

        # 最终现场截图：无论 PASS/FAIL/REVIEW 都留证（语义 FAIL 也需要失败现场）
        Path("screenshots").mkdir(exist_ok=True)
        final_shot = f"screenshots/run_{run_id}_final.png"
        try:
            adapter.screenshot(final_shot)
            state.screenshots.append(final_shot)
        except Exception:
            pass
        oracle = adapter.get_benchmark_oracle()

        def _persist(conn):
            """把最终结果写回 runs 表（含证据引用解析）。"""
            # 只更新 runs 元数据（steps 已由 on_step 实时落库）
            metrics = {
                "actions": state.steps_taken,
                "llm_calls": state.llm_calls,
                "dom_calls": state.dom_calls,
                "visual_calls": state.visual_calls,
                "input_tokens": state.input_tokens,
                "output_tokens": state.output_tokens,
                "model_latency_ms": state.model_latency_ms,
                "decision_mode": state.decision_mode,
                "decision_model_failures": state.decision_model_failures,
                "retries": state.retry_count,
            }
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
                        quote = str(r.get("quote") or "")
                        entry["resolved"] = quote if quote and quote in snap.body_text else None
                refs.append(entry)
            conn.execute(
                "UPDATE runs SET status = ?, phase = 'completed', finished_at = ?, duration = ?, "
                "metrics_json = ?, fail_reason = ?, failure_code = ?, judgment_json = ?, "
                "oracle_json = ?, screenshots_json = ?, assertions_json = ? "
                "WHERE id = ?",
                (state.test_status,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 round(state.elapsed, 2),
                 json.dumps(metrics),
                 state.fail_reason or "",
                 state.failure_code or "",
                 json.dumps(state.judgment, ensure_ascii=False),
                 json.dumps(oracle, ensure_ascii=False),
                 json.dumps(state.screenshots),
                 json.dumps({
                     "deterministic": [
                         {"kind": a.kind, "target": a.target, "ok": ok}
                         for a, ok in state.assertion_results
                     ],
                     "agent": {
                         "verdict": state.agent_verdict,
                         "completion_claim": state.completion_claim,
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
        error_text = f"{type(e).__name__}: {e}"
        if "模型" in error_text or "model" in error_text.casefold():
            failure_code = "MODEL_ERROR"
        elif isinstance(e, (AttributeError, NotImplementedError)):
            failure_code = "ACTION_UNSUPPORTED"
        else:
            failure_code = "GOAL_NOT_MET"
        def _mark_error(conn):
            """异常时把 run 标记为 error。"""
            conn.execute(
                "UPDATE runs SET status = 'error', phase = 'completed', finished_at = ?, "
                "fail_reason = ?, failure_code = ?, judgment_json = ? WHERE id = ?",
                (
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    error_text,
                    failure_code,
                    json.dumps({
                        "status": "error",
                        "failure_code": failure_code,
                        "reason": error_text,
                    }, ensure_ascii=False),
                    run_id,
                ),
            )
        db.write(_mark_error)
    finally:
        if adapter is not None:
            try:
                adapter.close()
            except Exception:
                pass
        _running_runs.pop(run_id, None)


def make_tc_snapshot(tc: dict) -> dict:
    """运行时测试用例配置快照：Run 是不可变历史事实，保存当时的配置。

    Test Case 可被编辑（产生新 revision），但已开始的 Run 永远引用这份快照。
    """
    return {
        "project_id": tc.get("project_id"),
        "project_name": tc.get("project_name", ""),
        "base_url": tc.get("base_url", ""),
        "revision": tc.get("revision", 1),
        "name": tc["name"],
        "start_url": tc["start_url"],
        "goal": tc["goal"],
        "assertions": tc.get("assertions") or [],
        "max_steps": tc.get("max_steps", 25),
        "timeout": tc.get("timeout", 120),
    }


def execute_run_in_batch(tc: dict, batch_id: int, cancel_event,
                         config_override: dict | None = None) -> None:
    """批次内的一个 run：应用该用例的配置覆盖（timeout/max_steps）→ 快照落库 → 执行。"""
    tc = dict(tc)
    if config_override:
        for key in ("timeout", "max_steps"):
            v = config_override.get(key)
            if v is not None and v > 0:
                tc[key] = v
    snapshot = json.dumps(make_tc_snapshot(tc), ensure_ascii=False)

    def _insert(conn):
        cur = conn.execute(
            "INSERT INTO runs (test_case_id, batch_id, status, phase, created_at, tc_snapshot_json) "
            "VALUES (?, ?, 'queued', 'queued', ?, ?)",
            (tc["id"], batch_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), snapshot),
        )
        return cur.lastrowid
    run_id = db.write(_insert)
    execute_run(run_id, tc, cancel_event=cancel_event)


def make_phase_persister(run_id: int):
    """生成运行阶段持久化回调，供详情页展示 AI 当前状态。"""
    def persist(phase: str) -> None:
        db.write(lambda conn: conn.execute(
            "UPDATE runs SET phase = ? WHERE id = ? AND status = 'running'",
            (phase, run_id),
        ))
    return persist


def make_step_persister(run_id: int):
    """on_step 回调：每步实时 INSERT run_steps（含语义状态）+ 刷新 runs 指标。

    这样前端 2s 轮询时能逐步看到：执行轨迹、每步的「当前判断」与子目标进展。
    """
    def persist(step, state) -> None:
        """on_step 回调：每步实时落库。"""
        def _write(conn):
            """写入 run_steps 一行 + 刷新 runs 指标。"""
            conn.execute(
                "INSERT INTO run_steps (run_id, seq, action, element_id, target_element_id, "
                "observation_id, action_data_json, text, url, status, reason, screenshot_path, state_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, step.seq, step.action, step.element_id, step.target_element_id,
                 step.observation_id, json.dumps(step.action_data),
                 step.text, step.url, step.status, step.reason, step.screenshot_path or "",
                 json.dumps({
                     "state_summary": step.state_summary,
                     "plan_progress": [p.model_dump() for p in step.plan_progress],
                     "verdict": step.verdict,
                     "completion_claim": step.completion_claim,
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
                    "dom_calls": state.dom_calls,
                    "visual_calls": state.visual_calls,
                    "input_tokens": state.input_tokens,
                    "output_tokens": state.output_tokens,
                    "model_latency_ms": state.model_latency_ms,
                    "decision_mode": state.decision_mode,
                    "decision_model_failures": state.decision_model_failures,
                    "retries": state.retry_count,
                }), run_id),
            )
        db.write(_write)
    return persist
