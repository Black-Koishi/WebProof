"""单次 Test Run 执行装配：浏览器、决策器、运行时与实时持久化。"""
import threading
from datetime import datetime
from pathlib import Path

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Assertion
from backend.domain.run_task import make_run_snapshot
from backend.persistence.sqlite import run_store
from backend.reasoning.decision_factory import make_decide
from backend.services.runtime import QARuntime

_running_runs: dict[int, threading.Thread] = {}


def start_run_thread(run_id: int, tc: dict, cancel_event=None) -> threading.Thread:
    """创建 run 后启动后台执行线程（登记到 _running_runs，daemon 随进程退出）。

    Args:
        run_id: 测试执行 ID。
        tc: 当前测试用例数据。
        cancel_event: 通知工作线程停止的事件。

    Returns:
        已经启动的后台执行线程。
    """
    t = threading.Thread(target=execute_run, args=(run_id, tc, cancel_event), daemon=True)
    _running_runs[run_id] = t
    t.start()
    return t


def execute_run(run_id: int, tc: dict, cancel_event: "threading.Event | None" = None) -> None:
    """后台执行：QARuntime 跑测试目标；每步经 on_step 实时落库（前端实时可见）。

    cancel_event：任务取消事件——触发时护栏立即中断，run 置 cancelled。

    Args:
        run_id: 测试执行 ID。
        tc: 当前测试用例数据。
        cancel_event: 通知工作线程停止的事件。

    Returns:
        无返回值。
    """
    assertions = [Assertion(**a) for a in tc["assertions"]]
    # 被测网站地址来自 Project（PRD：用户给出网站地址），任意网站可测
    base_url = tc.get("base_url") or "http://localhost:8000"
    adapter = None
    try:
        if cancel_event is not None and cancel_event.is_set():
            run_store.cancel_queued_run(
                run_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
            return
        started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not run_store.claim_run(run_id, started):
            return
        adapter = BrowserAdapter(headless=True, base_url=base_url)
        runtime = QARuntime(
            adapter=adapter,
            decide_fn=make_decide(browser_adapter=adapter),
            max_steps=tc["max_steps"],
            timeout_seconds=tc["timeout"],
            step_screenshots=True,          # 每步截图（Artifacts）
            screenshot_dir="screenshots",
            screenshot_prefix=f"run_{run_id}",
            on_step=make_step_persister(run_id),  # 实时落库：轨迹/语义状态逐步可见
            cancel_check=(lambda: cancel_event.is_set()) if cancel_event else None,
            on_phase=make_phase_persister(run_id),
            trace_metadata={
                "local_run_id": run_id,
                "project_id": tc.get("project_id"),
                "test_revision": tc.get("revision"),
            },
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
                "navigation_errors": state.navigation_errors,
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
                    el = next((e for e in snap.elements if e.index == r.get("source_id")), None)
                    entry["resolved"] = el.text if el else None
                elif stype == "url":
                    entry["resolved"] = snap.url
                elif stype == "title":
                    entry["resolved"] = snap.title
                elif stype == "body":
                    quote = str(r.get("quote") or "")
                    entry["resolved"] = quote if quote and quote in snap.body_text else None
            refs.append(entry)
        run_store.complete_run(run_id, {
            "status": state.test_status,
            "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "duration": round(state.elapsed, 2),
            "metrics": metrics,
            "fail_reason": state.fail_reason,
            "failure_code": state.failure_code,
            "judgment": state.judgment,
            "oracle": oracle,
            "screenshots": state.screenshots,
            "assertions": {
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
            },
        })
    except Exception as e:
        # 线程内未捕获异常 → run 置 error 并记录原因
        error_text = f"{type(e).__name__}: {e}"
        if "模型" in error_text or "model" in error_text.casefold():
            failure_code = "MODEL_ERROR"
        elif isinstance(e, (AttributeError, NotImplementedError)):
            failure_code = "ACTION_UNSUPPORTED"
        else:
            failure_code = "GOAL_NOT_MET"
        run_store.mark_run_error(
            run_id,
            finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            reason=error_text,
            failure_code=failure_code,
            judgment={
                        "status": "error",
                        "failure_code": failure_code,
                        "reason": error_text,
            },
        )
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

    Args:
        tc: 当前测试用例数据。

    Returns:
        处理得到的结构化数据。
    """
    return make_run_snapshot(tc)


def make_phase_persister(run_id: int):
    """生成运行阶段持久化回调，供详情页展示 AI 当前状态。

    Args:
        run_id: 测试执行 ID。

    Returns:
        绑定当前测试执行 ID 的持久化回调。
    """
    def persist(phase: str) -> None:
        """仅更新仍处于 running 状态的执行阶段。

        Args:
            phase: 测试执行当前阶段。

        Returns:
            无返回值。
        """
        run_store.set_phase(run_id, phase)
    return persist


def make_step_persister(run_id: int):
    """on_step 回调：每步实时 INSERT run_steps（含语义状态）+ 刷新 runs 指标。

    这样前端 2s 轮询时能逐步看到：执行轨迹、每步的「当前判断」与子目标进展。

    Args:
        run_id: 测试执行 ID。

    Returns:
        绑定当前测试执行 ID 的持久化回调。
    """
    def persist(step, state) -> None:
        """on_step 回调：每步实时落库。

        Args:
            step: 当前执行步骤。
            state: 当前测试执行的 Agent 状态。

        Returns:
            无返回值。
        """
        run_store.append_step(run_id, {
            "seq": step.seq,
            "action": step.action,
            "element_id": step.element_id,
            "target_element_id": step.target_element_id,
            "observation_id": step.observation_id,
            "action_data": step.action_data,
            "text": step.text,
            "url": step.url,
            "status": step.status,
            "reason": step.reason,
            "screenshot_path": step.screenshot_path,
            "semantic": {
                     "state_summary": step.state_summary,
                     "plan_progress": [p.model_dump() for p in step.plan_progress],
                     "verdict": step.verdict,
                     "completion_claim": step.completion_claim,
                     "dialogs": step.dialogs,
            },
        }, {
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
        })
    return persist
