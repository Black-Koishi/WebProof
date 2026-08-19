"""QA Runtime：基于 LangGraph 的 Agent 编排层（D2+ 产出，架构决策 v2.0）。

决策变更：v1.1 曾因「计划用 Browser Use 做 Agent」而不用 LangGraph；
自研 Agent 后（v1.1 确定不用 Browser Use），Agent Loop 是我们的核心，
编排交给 LangGraph（StateGraph + 条件边），精力集中在 QA 领域层
（Observation / Action Schema / 断言 / 恢复语义）。见 docs/project2-final.md。

循环图（对应设计文档附录：Observe→Decide→Act→Evaluate→Recover）：

    START → observe ──(护栏 OK)──> decide ──> act ──(继续)──> observe（循环）
              │                       │          │
              └─(护栏触顶)──> END     └─(失败)──> observe（re-plan）
                                         │
                                         └─(finish)──> evaluate ──> END

护栏（任一触顶 → STOP + 保存现场）：
    max_steps=25 / max_retries_per_step=3 / max_llm_calls=30 / timeout_seconds=120
"""
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from langgraph.graph import END, START, StateGraph

from backend.browser_adapter import BrowserAdapter
from backend.contracts import Action, Assertion, PageSnapshot

# ── 护栏 ──────────────────────────────────────────────
MAX_STEPS = 25
MAX_RETRIES_PER_STEP = 3
MAX_LLM_CALLS = 30
TIMEOUT_SECONDS = 120

# 决策函数签名：PageSnapshot + goal + 运行状态 → 下一步 Action（None = 决策失败）
DecideFn = Callable[[PageSnapshot, str, "AgentState"], Optional[Action]]

# 单次 run 的节点调用上限（循环步数 × 每步节点数，留裕量）
RECURSION_LIMIT = 300


@dataclass
class RunStep:
    """逐步记录：一步 Action + 结果（对应 run_steps 表雏形）。"""
    seq: int
    action: str
    element_id: Optional[int]
    text: Optional[str]
    url: str
    status: str  # ok / retried / error
    reason: str = ""


@dataclass
class AgentState:
    """运行状态（契约 §3.3 AgentState 的 LangGraph State 映射，MVP 用 dataclass）。

    契约原定义是 TypedDict；dataclass 支持属性访问，d2/d3 验收脚本
    以 state.xxx 方式读写，保持接口不变。
    """
    goal: str
    assertions: list[Assertion] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)          # 粗粒度计划（MVP 空）
    page_snapshot: Optional[PageSnapshot] = None           # 当前快照
    current_action: Optional[Action] = None                # decide 产物，act 消费
    action_history: list[RunStep] = field(default_factory=list)
    observations: list[PageSnapshot] = field(default_factory=list)
    retry_count: int = 0
    llm_calls: int = 0
    screenshots: list[str] = field(default_factory=list)
    steps_taken: int = 0
    started_at: float = field(default_factory=time.monotonic)
    test_status: str = "running"  # running / passed / failed / error / review
    fail_reason: str = ""
    assertion_results: list[tuple] = field(default_factory=list)  # (Assertion, bool) 确定性断言
    semantic_results: list[dict] = field(default_factory=list)    # 语义断言裁决（PASS/FAIL/REVIEW）

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at


class QARuntime:
    """LangGraph 循环图：观察 → 决策 → 执行 → 评估（finish gate）。"""

    def __init__(
        self,
        adapter: BrowserAdapter,
        decide_fn: DecideFn,
        max_steps: int = MAX_STEPS,
        timeout_seconds: float = TIMEOUT_SECONDS,
        step_screenshots: bool = False,
        screenshot_dir: str = "screenshots",
        screenshot_prefix: str = "run",
        semantic_evaluator=None,
    ):
        self.adapter = adapter
        self.decide_fn = decide_fn
        self.max_steps = max_steps
        self.timeout_seconds = timeout_seconds
        # 每步截图（PRD §12：Artifacts 展示每一步证据）
        self.step_screenshots = step_screenshots
        self.screenshot_dir = screenshot_dir
        self.screenshot_prefix = screenshot_prefix
        # 语义评估器（默认 LLM Evaluator，可注入以便测试）
        if semantic_evaluator is None:
            from backend.llm import evaluate_semantics
            semantic_evaluator = evaluate_semantics
        self.semantic_evaluator = semantic_evaluator
        self.graph = self._build_graph()

    # ── 图构建（Observe→Decide→Act→Evaluate 循环图）──
    def _build_graph(self) -> StateGraph:
        g = StateGraph(AgentState)
        g.add_node("observe", self._observe)
        g.add_node("decide", self._decide)
        g.add_node("act", self._act)
        g.add_node("evaluate", self._evaluate)
        g.add_edge(START, "observe")
        g.add_conditional_edges("observe", self._route_after_observe, {
            "decide": "decide",
            "end": END,
        })
        g.add_edge("decide", "act")
        g.add_conditional_edges("act", self._route_after_act, {
            "observe": "observe",
            "evaluate": "evaluate",
            "end": END,
        })
        g.add_edge("evaluate", END)
        return g.compile()

    # ── 入口 ──────────────────────────────────────────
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
        result = self.graph.invoke(state, config={"recursion_limit": RECURSION_LIMIT})
        # LangGraph 1.x invoke 返回 dict 表示，转回 AgentState（d2/d3 脚本按属性访问）
        return result if isinstance(result, AgentState) else AgentState(**result)

    # ── 节点：观察 ────────────────────────────────────
    def _observe(self, state: AgentState) -> dict:
        # 护栏检查（任一触顶 → STOP + 保存现场，路由到 END）
        # 注意：LangGraph 1.x 节点内 mutate 不写回，必须显式返回 updates
        if state.steps_taken >= self.max_steps:
            self._stop(state, "failed", f"max_steps 触顶（{self.max_steps}）")
            self._save_scene(state, "max_steps")
            return {"test_status": state.test_status, "fail_reason": state.fail_reason,
                    "screenshots": list(state.screenshots)}
        if state.llm_calls >= MAX_LLM_CALLS:
            self._stop(state, "failed", f"max_llm_calls 触顶（{MAX_LLM_CALLS}）")
            self._save_scene(state, "max_llm_calls")
            return {"test_status": state.test_status, "fail_reason": state.fail_reason,
                    "screenshots": list(state.screenshots)}
        if state.elapsed > self.timeout_seconds:
            self._stop(state, "failed", f"timeout（{self.timeout_seconds}s）")
            self._save_scene(state, "timeout")
            return {"test_status": state.test_status, "fail_reason": state.fail_reason,
                    "screenshots": list(state.screenshots)}
        if state.retry_count > MAX_RETRIES_PER_STEP:
            self._stop(state, "failed", f"重试次数触顶（{MAX_RETRIES_PER_STEP}）")
            self._save_scene(state, "retry_limit")
            return {"test_status": state.test_status, "fail_reason": state.fail_reason,
                    "screenshots": list(state.screenshots)}

        snap = self.adapter.observe()
        return {
            "page_snapshot": snap,
            "observations": [*state.observations, snap],
        }

    # ── 节点：决策 ────────────────────────────────────
    def _decide(self, state: AgentState) -> dict:
        act = self.decide_fn(state.page_snapshot, state.goal, state)
        # decide_fn 可能直接 mutate state（如 d2/d3 的 llm_calls += 1），
        # LangGraph 不写回 mutate，这里显式回写计数
        if act is None:
            # 决策失败（LLM 与规则回退均不可用）→ 计数后重试（护栏兜底）
            return {
                "current_action": None,
                "llm_calls": state.llm_calls,
                "retry_count": state.retry_count + 1,
            }
        return {
            "current_action": act,
            "llm_calls": state.llm_calls,
            "retry_count": state.retry_count,
        }

    # ── 节点：执行（含两层失败恢复，见设计文档 §5）──────
    def _act(self, state: AgentState) -> dict:
        act = state.current_action
        if act is None:
            # 决策失败 → 路由回 observe 重新观察（护栏兜底）
            return {}

        if act.action == "finish":
            # finish gate：路由到 evaluate，最终判定权在确定性断言
            return {"current_action": act}

        step = RunStep(
            seq=state.steps_taken + 1,
            action=act.action,
            element_id=act.element_id,
            text=act.text,
            url=state.page_snapshot.url if state.page_snapshot else "",
            status="ok",
            reason=act.reason,
        )

        # 单步重试循环（≤ max_retries_per_step 次）
        step_retries = 0
        while True:
            try:
                self._execute(act, state, step)
                # 每步截图（Artifacts：每一步的执行证据）
                if self.step_screenshots:
                    try:
                        path = f"{self.screenshot_dir}/{self.screenshot_prefix}_step{step.seq}.png"
                        self.adapter.screenshot(path)
                        step.screenshot_path = path
                    except Exception:
                        pass
                return {
                    "current_action": None,
                    "action_history": [*state.action_history, step],
                    "steps_taken": state.steps_taken + 1,
                    "screenshots": list(state.screenshots),
                }
            except Exception as e:
                state.retry_count += 1
                step_retries += 1
                err = f"{type(e).__name__}: {e}"
                if "not found in current page" in str(e):
                    # 第一层：快照里没有该元素（决策选了过期 index）
                    # → 记录后路由回 observe，重新观察 + re-plan
                    step.status = "retried"
                    step.reason = f"{act.reason} | 元素不存在，重新观察规划 | {err}"
                    return {
                        "current_action": None,
                        "action_history": [*state.action_history, step],
                        "retry_count": state.retry_count,
                        "screenshots": list(state.screenshots),
                    }
                if step_retries >= MAX_RETRIES_PER_STEP:
                    # 第二层：操作超时等，重试同一动作 ≤3 次后仍失败 → 保存现场
                    step.status = "error"
                    step.reason = f"{act.reason} | 重试 {step_retries} 次仍失败 | {err}"
                    self._stop(state, "error", f"执行失败：{step.reason}")
                    self._save_scene(state, "exec_error")
                    return {
                        "current_action": None,
                        "action_history": [*state.action_history, step],
                        "test_status": state.test_status,
                        "fail_reason": state.fail_reason,
                        "screenshots": list(state.screenshots),
                    }
                # 否则重试同一动作（不重新观察、不重新决策）

    # ── 节点：评估（finish gate）──────────────────────
    def _evaluate(self, state: AgentState) -> dict:
        self._run_assertions(state)
        return {
            "test_status": state.test_status,
            "fail_reason": state.fail_reason,
            "assertion_results": state.assertion_results,
            "semantic_results": state.semantic_results,
        }

    # ── 条件路由 ──────────────────────────────────────
    def _route_after_observe(self, state: AgentState) -> str:
        return "end" if state.test_status != "running" else "decide"

    def _route_after_act(self, state: AgentState) -> str:
        if state.test_status != "running":
            return "end"
        if state.current_action is not None and state.current_action.action == "finish":
            return "evaluate"
        return "observe"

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

    # ── finish gate：两层判定（硬约束优先，语义评估器可独立判 FAIL）──
    # 判定表：
    #   硬断言 FAIL           → FAIL（LLM 无权改成 PASS）
    #   硬断言全过 + 无语义   → PASS
    #   硬断言全过 + 语义 PASS → PASS
    #   硬断言全过 + 语义 FAIL → FAIL
    #   硬断言全过 + 语义 REVIEW → REVIEW（需人工确认）
    # Agent 的 finish 永远不代表 PASS，只表示「操作阶段结束，进入验收」。
    def _run_assertions(self, state: AgentState) -> None:
        a = self.adapter
        det = [x for x in state.assertions if x.kind != "semantic"]
        sem = [x for x in state.assertions if x.kind == "semantic"]

        # 第一层：确定性断言（代码执行，不经过 LLM）
        results: list[tuple] = []
        for asrt in det:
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

        det_failed = [asrt for asrt, ok in results if not ok]
        if det_failed:
            # 硬断言失败 → FAIL，不进入语义评估（LLM 不可推翻）
            self._stop(
                state,
                "failed",
                f"确定性断言失败：{len(det_failed)}/{len(results)} 未通过 "
                f"({[x.kind + ':' + x.target for x in det_failed]})",
            )
            return

        # 第二层：语义断言（LLM Evaluator 独立裁决）
        if sem:
            verdicts = None
            if self.semantic_evaluator is not None:
                verdicts = self.semantic_evaluator(state.page_snapshot, state.goal, sem)
            if verdicts is None:
                # 评估器不可用（LLM 失败/解析失败）→ 保守 REVIEW
                state.semantic_results = [
                    {"target": x.target, "verdict": "REVIEW", "confidence": 0.0,
                     "reason": "语义评估器不可用，需人工确认", "evidence": []}
                    for x in sem
                ]
                self._stop(state, "review", "语义评估器不可用，需人工确认")
                return
            state.semantic_results = verdicts
            if any(v["verdict"] == "FAIL" for v in verdicts):
                fails = [v for v in verdicts if v["verdict"] == "FAIL"]
                self._stop(
                    state, "failed",
                    f"语义断言判定 FAIL（{len(fails)}/{len(verdicts)} 条）："
                    f"{'; '.join(v['reason'] or v['target'] for v in fails)}",
                )
            elif any(v["verdict"] == "REVIEW" for v in verdicts):
                self._stop(state, "review", "语义断言证据不足，需人工确认")
            else:
                self._stop(state, "passed", "硬断言通过 + 语义断言判定 PASS")
            return

        # 无语义断言
        self._stop(state, "passed", "所有断言通过" if results else "无断言，信任 Agent 完成")

    # ── 现场保存（失败时留证：截图 + 失败原因）────────
    def _save_scene(self, state: AgentState, tag: str) -> None:
        try:
            path = f"screenshots/run_fail_{tag}.png"
            self.adapter.screenshot(path)
            state.screenshots.append(path)
        except Exception:
            pass

    @staticmethod
    def _stop(state: AgentState, status: str, reason: str) -> None:
        state.test_status = status
        state.fail_reason = reason
