"""QA Runtime：Agent 主循环（D2 产出，见 docs/project2-final.md §2/§3.3）。

MVP 用普通 Python 状态对象承载 AgentState（契约不变，后续若引入 LangGraph
可直接映射为 State）。核心循环：

    while steps < max_steps:
        observation = observe_page()
        action = decide(goal, observation, history)
        result = execute(action)
        history.append(...)
        if action == "finish": return run_assertions()

护栏（任一触顶 → STOP + 保存现场）：
    max_steps=25 / max_retries_per_step=3 / max_llm_calls=30 / timeout_seconds=120
"""
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from backend.browser_adapter import BrowserAdapter
from backend.contracts import Action, Assertion, PageSnapshot

# ── 护栏 ──────────────────────────────────────────────
MAX_STEPS = 25
MAX_RETRIES_PER_STEP = 3
MAX_LLM_CALLS = 30
TIMEOUT_SECONDS = 120

# 决策函数签名：PageSnapshot + goal + 运行状态 → 下一步 Action（None = 决策失败）
DecideFn = Callable[[PageSnapshot, str, "AgentState"], Optional[Action]]


@dataclass
class RunStep:
    """逐步记录：一步 Action + 结果（对应 run_steps 表雏形）。"""
    seq: int
    action: str
    element_id: Optional[int]
    text: Optional[str]
    url: str
    status: str  # ok / error
    reason: str = ""


@dataclass
class AgentState:
    """运行状态（对应契约 §3.3 AgentState + 运行时字段）。"""
    goal: str
    assertions: list[Assertion] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)          # 粗粒度计划（MVP 空）
    page_snapshot: Optional[PageSnapshot] = None           # 当前快照
    action_history: list[RunStep] = field(default_factory=list)
    observations: list[PageSnapshot] = field(default_factory=list)
    retry_count: int = 0
    llm_calls: int = 0
    screenshots: list[str] = field(default_factory=list)
    steps_taken: int = 0
    started_at: float = field(default_factory=time.monotonic)
    test_status: str = "running"  # running / passed / failed / error
    fail_reason: str = ""
    assertion_results: list[tuple] = field(default_factory=list)  # (Assertion, bool)

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at


class QARuntime:
    """自研 Agent Loop：观察 → 决策 → 执行 → 记录，finish 时跑确定性断言。"""

    def __init__(
        self,
        adapter: BrowserAdapter,
        decide_fn: DecideFn,
        max_steps: int = MAX_STEPS,
        timeout_seconds: float = TIMEOUT_SECONDS,
    ):
        self.adapter = adapter
        self.decide_fn = decide_fn
        self.max_steps = max_steps
        self.timeout_seconds = timeout_seconds

    # ── 主循环 ──────────────────────────────────────
    def run(
        self,
        goal: str,
        assertions: Optional[list[Assertion]] = None,
        start_url: str = "/",
    ) -> AgentState:
        state = AgentState(goal=goal, assertions=assertions or [])

        try:
            self.adapter.navigate(start_url)
        except Exception as e:
            self._stop(state, "error", f"初始导航失败：{type(e).__name__}: {e}")
            return state

        while True:
            # 护栏检查
            if state.steps_taken >= self.max_steps:
                self._stop(state, "failed", f"max_steps 触顶（{self.max_steps}）")
                self._save_scene(state, "max_steps")
                break
            if state.llm_calls >= MAX_LLM_CALLS:
                self._stop(state, "failed", f"max_llm_calls 触顶（{MAX_LLM_CALLS}）")
                self._save_scene(state, "max_llm_calls")
                break
            if state.elapsed > self.timeout_seconds:
                self._stop(state, "failed", f"timeout（{self.timeout_seconds}s）")
                self._save_scene(state, "timeout")
                break
            # 失败恢复上限：单步重试/re-plan 累计 ≤ max_retries_per_step
            if state.retry_count > MAX_RETRIES_PER_STEP:
                self._stop(state, "failed", f"重试次数触顶（{MAX_RETRIES_PER_STEP}）")
                self._save_scene(state, "retry_limit")
                break

            # ① 观察（index 只对本次快照有效）
            snap = self.adapter.observe()
            state.page_snapshot = snap
            state.observations.append(snap)

            # ② 决策（Pydantic 校验由契约保证；None = 决策失败 → 重新观察再试）
            act = self.decide_fn(snap, goal, state)
            if act is None:
                state.retry_count += 1
                continue

            step = RunStep(
                seq=state.steps_taken + 1,
                action=act.action,
                element_id=act.element_id,
                text=act.text,
                url=snap.url,
                status="ok",
                reason=act.reason,
            )

            # ③ 执行（单步重试循环，≤ max_retries_per_step 次）
            step_retries = 0
            while True:
                try:
                    if act.action == "finish":
                        # finish gate：最终判定权在确定性断言
                        self._run_assertions(state)
                        return state
                    self._execute(act, state, step)
                    state.action_history.append(step)
                    state.steps_taken += 1
                    break
                except Exception as e:
                    state.retry_count += 1
                    step_retries += 1
                    err = f"{type(e).__name__}: {e}"
                    if "not found in current page" in str(e):
                        # 第一层：快照里没有该元素（决策选了过期 index）
                        # → 记录后跳出，外层循环重新 observe + re-plan
                        step.status = "retried"
                        step.reason = f"{act.reason} | 元素不存在，重新观察规划 | {err}"
                        state.action_history.append(step)
                        break
                    if step_retries >= MAX_RETRIES_PER_STEP:
                        # 第二层：操作超时等，重试同一动作 ≤3 次后仍失败 → 保存现场
                        step.status = "error"
                        step.reason = f"{act.reason} | 重试 {step_retries} 次仍失败 | {err}"
                        state.action_history.append(step)
                        self._stop(state, "error", f"执行失败：{step.reason}")
                        self._save_scene(state, "exec_error")
                        return state
                    # 否则重试同一动作（不重新观察、不重新决策）

        return state

    # ── 现场保存（失败时留证：截图 + 失败原因）────────
    def _save_scene(self, state: AgentState, tag: str) -> None:
        try:
            path = f"screenshots/run_fail_{tag}.png"
            self.adapter.screenshot(path)
            state.screenshots.append(path)
        except Exception:
            pass

    # ── 执行层（动作分发，Playwright 只做确定性执行）──
    def _execute(self, act: Action, state: AgentState, step: RunStep) -> None:
        a = self.adapter
        if act.action == "navigate":
            a.navigate(act.text or "/")
        elif act.action == "click":
            a.click(act.element_id)
        elif act.action == "input":
            a.input(act.element_id, act.text or "")
        elif act.action == "scroll":
            a.scroll(act.text or "down")
        elif act.action == "wait":
            a.wait(int(act.text or 500))
        elif act.action == "screenshot":
            path = f"screenshots/run_step{step.seq}.png"
            a.screenshot(path)
            state.screenshots.append(path)

    # ── finish gate：确定性断言判定 PASS/FAIL ────────
    def _run_assertions(self, state: AgentState) -> None:
        a = self.adapter
        results: list[tuple] = []
        for asrt in state.assertions:
            if asrt.kind == "url_contains":
                ok = a.assert_url_contains(asrt.target)
            elif asrt.kind == "text_visible":
                ok = a.assert_text_visible(asrt.target)
            elif asrt.kind == "element_visible":
                ok = a.assert_element_visible(asrt.role or "", asrt.name or "")
            else:
                ok = False
            results.append((asrt, ok))

        state.assertion_results = results
        if not results or all(ok for _, ok in results):
            self._stop(state, "passed", "所有断言通过" if results else "无断言，信任 Agent 完成")
        else:
            failed = [asrt for asrt, ok in results if not ok]
            self._stop(
                state,
                "failed",
                f"断言失败：{len(failed)}/{len(results)} 未通过 "
                f"({[a.kind + ':' + a.target for a in failed]})",
            )

    @staticmethod
    def _stop(state: AgentState, status: str, reason: str) -> None:
        state.test_status = status
        state.fail_reason = reason
