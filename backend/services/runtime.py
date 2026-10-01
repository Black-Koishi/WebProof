"""QA Runtime：基于 LangGraph 的 Agent 编排层。

行动模型每轮维护 state_summary / plan_progress；finish 只停止操作并提交
completion_claim。最终 PASS/FAIL/REVIEW 由新上下文中的独立语义裁决、
可选视觉裁决和确定性校验共同决定。

循环图：

    START → observe → decide ─┬─→ act ────────────→ observe
                              ├─→ visual_decide ─→ visual_act ─→ observe
                              ├─→ final_gate ─────→ END
                              └─→ guard ──────────→ END

护栏（任一触顶 → 自动 REVIEW + 保存现场）：
    max_steps=25 / max_retries_per_step=3 / max_llm_calls=30 / timeout_seconds=120

final gate 判定表由 backend.reasoning.judgment.VerdictEngine 集中维护。
"""
import logging
import time
from typing import Optional

from langgraph.graph import END, START, StateGraph

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Action, Assertion, EvidenceRef, PageSnapshot, PlanStep
from backend.execution.action_executor import ActionExecutor, StaleObservationError
from backend.execution.observation_tracker import ObservationTracker, snapshot_fingerprint
from backend.services.evaluation import FinalGate
from backend.services.langsmith_tracing import langsmith_trace_context
from backend.domain.state import AgentState, DecideFn, RunStep, StepCallback

# ── 护栏 ──────────────────────────────────────────────
MAX_STEPS = 25
MAX_RETRIES_PER_STEP = 3
MAX_LLM_CALLS = 30
TIMEOUT_SECONDS = 120

# 单次 run 的节点调用上限（循环步数 × 每步节点数，留裕量）
RECURSION_LIMIT = 300
_logger = logging.getLogger(__name__)
_TRANSIENT_NAVIGATION_ERRORS = (
    "net::ERR_TIMED_OUT", "net::ERR_CONNECTION_TIMED_OUT",
    "net::ERR_CONNECTION_RESET", "net::ERR_CONNECTION_CLOSED",
    "net::ERR_NETWORK_CHANGED",
)


def _dedupe_evidence_refs(refs: list[EvidenceRef]) -> list[EvidenceRef]:
    """对指向同一不可变观察事实的证据引用去重。

    Args:
        refs: 需要去重的结构化证据引用。

    Returns:
        保留原有顺序的唯一证据引用列表。
    """
    unique_refs = []
    seen_refs = set()
    for ref in refs:
        key = (ref.observation_id, ref.source_type, ref.source_id, ref.quote)
        if key in seen_refs:
            continue
        seen_refs.add(key)
        unique_refs.append(ref)
    return unique_refs


def _merge_plan_progress(
    previous: list[PlanStep],
    current: list[PlanStep],
) -> list[PlanStep]:
    """当模型遗漏先前状态时，保留稳定的计划步骤及其证据。

    Args:
        previous: 运行时已保存的上一轮计划进展。
        current: 模型在当前轮返回的计划进展。

    Returns:
        合并并保留历史证据后的计划进展。
    """
    if not current:
        return list(previous)
    if not previous:
        return list(current)

    current_by_name = {step.step: step for step in current}
    merged = []
    previous_names = set()
    for old_step in previous:
        previous_names.add(old_step.step)
        new_step = current_by_name.get(old_step.step)
        if new_step is None:
            merged.append(old_step)
            continue
        refs = _dedupe_evidence_refs([
            *new_step.evidence_refs,
            *old_step.evidence_refs,
        ])
        merged.append(new_step.model_copy(update={"evidence_refs": refs}))

    merged.extend(step for step in current if step.step not in previous_names)
    return merged


class QARuntime:
    """LangGraph 循环图：观察 → 决策（语义理解贯穿）→ 执行 → 评估（final gate）。"""

    def __init__(
        self,
        adapter: BrowserAdapter,
        decide_fn: DecideFn,
        max_steps: int = MAX_STEPS,
        timeout_seconds: float = TIMEOUT_SECONDS,
        step_screenshots: bool = False,
        screenshot_dir: str = "screenshots",
        screenshot_prefix: str = "run",
        on_step: Optional[StepCallback] = None,
        vision_evaluator=None,
        semantic_evaluator=None,
        cancel_check=None,
        on_phase=None,
        trace_metadata: Optional[dict] = None,
    ):
        """初始化运行时：装配 adapter/决策函数/护栏参数/回调，并构建 LangGraph 图。

        Args:
            adapter: 浏览器或持久化适配器。
            decide_fn: 根据页面快照生成下一动作的决策函数。
            max_steps: 允许执行的最大动作步数。
            timeout_seconds: 允许执行的最长时间，单位为秒。
            step_screenshots: 是否为每个动作步骤保存截图。
            screenshot_dir: 运行截图的保存目录。
            screenshot_prefix: 运行截图文件名前缀。
            on_step: 每个执行步骤结束后的回调。
            vision_evaluator: 可选的独立视觉裁决函数。
            semantic_evaluator: 独立语义裁决函数。
            cancel_check: 用于检查运行任务是否已取消的回调。
            on_phase: 执行阶段发生变化时的回调。
            trace_metadata: 供 LangSmith 关联本地执行的非敏感元数据。
        """
        self.adapter = adapter
        self.decide_fn = decide_fn
        self.max_steps = max_steps
        self.timeout_seconds = timeout_seconds
        self.max_visual_calls = 6
        # 每步截图（Artifacts：每一步的执行证据）
        self.step_screenshots = step_screenshots
        self.screenshot_dir = screenshot_dir
        self.screenshot_prefix = screenshot_prefix
        # 每步回调：实时落库（前端实时展示执行过程）
        self.on_step = on_step
        # 取消检查：运行任务取消时返回 True → 护栏立即中断（run 置 cancelled）
        self.cancel_check = cancel_check
        self.on_phase = on_phase
        self.trace_metadata = dict(trace_metadata or {})
        # 视觉裁决器：默认按 env 配置（VISION_*）；None 表示关闭/未配置
        if vision_evaluator is False:
            self.vision_evaluator = None
        elif vision_evaluator is not None:
            self.vision_evaluator = vision_evaluator
        else:
            from backend.reasoning.llm import evaluate_visual, vision_enabled
            self.vision_evaluator = evaluate_visual if vision_enabled() else None
        if semantic_evaluator is not None:
            self.semantic_evaluator = semantic_evaluator
        else:
            from backend.reasoning.llm import evaluate_semantic
            self.semantic_evaluator = evaluate_semantic
        self.observation_tracker = ObservationTracker(adapter)
        self.action_executor = ActionExecutor(adapter)
        self.final_gate = FinalGate(
            adapter,
            semantic_evaluator=self.semantic_evaluator,
            vision_evaluator=self.vision_evaluator,
            max_visual_calls=self.max_visual_calls,
        )
        self.graph = self._build_graph()

    # ── 图构建（Observe→Decide→Act→Evaluate 循环图）──
    def _build_graph(self) -> StateGraph:
        """构建 observe→decide→act→evaluate 循环状态图并编译。

        Returns:
            编译前的 Agent 状态图。
        """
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

    def _navigate_initial(self, state: AgentState, start_url: str) -> bool:
        """只重试初始导航的暂时网络错误，最多三次，并保留每次错误。"""
        for attempt in range(1, 4):
            if self.cancel_check is not None and self.cancel_check():
                self._stop(state, "cancelled", "初始导航已取消")
                state.failure_code = "GUARD_EXHAUSTED"
                return False
            if state.elapsed >= self.timeout_seconds:
                self._stop(state, "review", "初始导航已达到用例时间上限")
                state.failure_code = "GUARD_EXHAUSTED"
                return False
            if attempt > 1:
                state.retry_count += 1
            try:
                self.adapter.navigate(start_url)
                return True
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                retryable = any(code in str(exc) for code in _TRANSIENT_NAVIGATION_ERRORS)
                state.navigation_errors.append({"attempt": attempt, "error": error, "retryable": retryable})
                _logger.warning("Initial navigation failed run=%s attempt=%s retryable=%s: %s",
                                self.trace_metadata.get("local_run_id"), attempt, retryable, error)
                if not retryable or attempt == 3:
                    self._stop(state, "error", f"初始导航失败（尝试 {attempt} 次）：{error}")
                    state.failure_code = "GOAL_NOT_MET"
                    state.judgment = {"status": "error", "failure_code": state.failure_code,
                                      "reason": state.fail_reason}
                    return False
                # 分段退避，允许取消或用例总时限及时阻止下一次尝试。
                for _ in range(attempt * 10):
                    if ((self.cancel_check is not None and self.cancel_check())
                            or state.elapsed >= self.timeout_seconds):
                        break
                    time.sleep(0.1)
        return False

    # ── 入口 ──────────────────────────────────────────
    def run(
        self,
        goal: str,
        assertions: Optional[list[Assertion]] = None,
        start_url: str = "/",
    ) -> AgentState:
        """测试入口：导航到目标页后跑状态机循环，返回最终 AgentState。

        Args:
            goal: 测试执行需要完成的目标。
            assertions: 测试结束后执行的确定性校验。
            start_url: 测试用例的起始相对地址或完整地址。

        Returns:
            执行结束后的完整 Agent 状态。
        """
        state = AgentState(goal=goal, assertions=assertions or [])
        self._set_phase("opening")
        if not self._navigate_initial(state, start_url):
            return state
        trace_metadata = {
            "component": "qa-runtime",
            **self.trace_metadata,
        }
        local_run_id = trace_metadata.get("local_run_id")
        run_name = (
            f"web-test-agent-run-{local_run_id}"
            if local_run_id is not None else "web-test-agent-run"
        )
        graph_config = {
            "recursion_limit": RECURSION_LIMIT,
            "run_name": run_name,
            "metadata": trace_metadata,
        }
        with langsmith_trace_context(metadata=trace_metadata, tags=["qa-run"]):
            result = self.graph.invoke(state, config=graph_config)
        # LangGraph 1.x invoke 返回 dict 表示，转回 AgentState（脚本按属性访问）
        return result if isinstance(result, AgentState) else AgentState(**result)

    # ── 节点：观察（含护栏 → 自动 REVIEW）─────────────
    def _observe(self, state: AgentState) -> dict:
        """观察节点：护栏检查→枚举页面快照→计算差分/停滞→生成初始锚点。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的结构化数据。
        """
        self._set_phase("observing")
        # 护栏检查：任一触顶 → 无法得出结论 → 自动 REVIEW + 保存现场
        # 注意：LangGraph 1.x 节点内 mutate 不写回，必须显式返回 updates
        for guard_hit, reason in self._guards(state):
            # 用户主动取消不是测试失败，也不应计入失败率。
            status = "cancelled" if guard_hit == "cancelled" else "review"
            self._stop(state, status, reason)
            if status == "review":
                state.failure_code = "GUARD_EXHAUSTED"
                state.judgment = {
                    "status": status,
                    "failure_code": state.failure_code,
                    "reason": reason,
                }
            self._save_scene(state, guard_hit)
            return {"test_status": state.test_status, "fail_reason": state.fail_reason,
                    "failure_code": state.failure_code,
                    "judgment": state.judgment,
                    "screenshots": list(state.screenshots)}

        return self.observation_tracker.capture(state)

    @staticmethod
    def _fingerprint(snap: PageSnapshot) -> str:
        """计算页面归一化指纹（URL+元素+正文+弹窗），用于停滞检测。

        Args:
            snap: 当前页面的结构化观察快照。

        Returns:
            处理得到的文本。
        """
        return snapshot_fingerprint(snap)

    def _guards(self, state: AgentState):
        """护栏检查：返回触顶的 (tag, 原因) 列表。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            已触发的护栏名称与原因列表。
        """
        hits = []
        if self.cancel_check is not None and self.cancel_check():
            hits.append(("cancelled", "批次已取消，执行中断"))
        if state.steps_taken >= self.max_steps:
            hits.append(("max_steps", f"max_steps 触顶（{self.max_steps}），Agent 未得出明确结论"))
        if state.llm_calls >= MAX_LLM_CALLS:
            hits.append(("max_llm_calls", f"max_llm_calls 触顶（{MAX_LLM_CALLS}），Agent 未得出明确结论"))
        if state.elapsed > self.timeout_seconds:
            hits.append(("timeout", f"timeout（{self.timeout_seconds}s），Agent 未得出明确结论"))
        if state.consecutive_failures > MAX_RETRIES_PER_STEP:
            hits.append(("retry_limit", f"连续失败 {state.consecutive_failures} 次超过单步重试上限"
                                        f"（{MAX_RETRIES_PER_STEP}），无法继续操作"))
        return hits

    # ── 节点：决策（语义理解贯穿：更新状态理解与进展）────
    def _decide(self, state: AgentState) -> dict:
        """决策节点：调 decide_fn 产出下一步 Action，回写语义状态与进展。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的结构化数据。
        """
        self._set_phase("deciding")
        act = self.decide_fn(state.page_snapshot, state.goal, state)
        # decide_fn 可能直接 mutate state（如 llm_calls += 1），
        # LangGraph 不写回 mutate，这里显式回写计数
        if act is None:
            # 决策失败（LLM 与规则回退均不可用）→ 计数后重试（护栏兜底）
            return {
                "current_action": None,
                "llm_calls": state.llm_calls,
                "dom_calls": state.dom_calls,
                "visual_calls": state.visual_calls,
                "input_tokens": state.input_tokens,
                "output_tokens": state.output_tokens,
                "model_latency_ms": state.model_latency_ms,
                "decision_mode": state.decision_mode,
                "decision_model_failures": state.decision_model_failures,
                "decision_model_error": state.decision_model_error,
                "spatial_required": state.spatial_required,
                "visual_budget_exhausted": state.visual_budget_exhausted,
                "retry_count": state.retry_count + 1,
                "consecutive_failures": state.consecutive_failures + 1,
            }
        effective_plan = _merge_plan_progress(state.plan_progress, act.plan_progress)
        if effective_plan != act.plan_progress:
            act = act.model_copy(update={"plan_progress": effective_plan})
        if act.action == "finish":
            # 已完成子目标的证据在产生时即持久化到 PlanStep。结束时自动汇总，
            # 避免模型仅凭最近五步历史重新构造早期 observation/element 引用。
            merged_refs = list(act.evidence_refs)
            for plan_step in effective_plan:
                merged_refs.extend(plan_step.evidence_refs)
            act = act.model_copy(update={
                "plan_progress": effective_plan,
                "evidence_refs": _dedupe_evidence_refs(merged_refs),
            })
        # 每轮语义状态流转：plan_progress 更新、replan 记录
        updates: dict = {
            "current_action": act,
            "llm_calls": state.llm_calls,
            "dom_calls": state.dom_calls,
            "visual_calls": state.visual_calls,
            "input_tokens": state.input_tokens,
            "output_tokens": state.output_tokens,
            "model_latency_ms": state.model_latency_ms,
            "decision_mode": state.decision_mode,
            "decision_model_failures": state.decision_model_failures,
            "decision_model_error": state.decision_model_error,
            "spatial_required": state.spatial_required,
            "visual_budget_exhausted": state.visual_budget_exhausted,
            "retry_count": state.retry_count,
        }
        if act.plan_progress:
            updates["plan_progress"] = act.plan_progress
            updates["plan"] = [p.step for p in act.plan_progress]
        if act.replan is not None:
            updates["replans"] = [*state.replans, act.replan.model_dump()]
        return updates

    # ── 节点：执行（含两层失败恢复，见设计文档 §5）──────
    def _act(self, state: AgentState) -> dict:
        """执行节点：分发动作到 adapter；失败则回观察重新决策（不盲重试）。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的结构化数据。
        """
        self._set_phase("acting")
        act = state.current_action
        if act is None:
            # 决策失败 → 路由回 observe 重新观察（护栏兜底）
            return {}

        if act.action == "finish":
            self._set_phase("verifying")
            # finish = 终止浏览器操作；completion_claim 不是最终裁决。
            # finish 也作为轨迹中的一步记录（含语义状态 + 截图 + verdict），
            # 保证执行流程有完整的收尾段，而不是悄悄结束。
            step = RunStep(
                seq=state.steps_taken + 1,
                action="finish",
                element_id=None,
                observation_id=(state.page_snapshot.observation_id if state.page_snapshot else None),
                text=None,
                url=state.page_snapshot.url if state.page_snapshot else "",
                status="ok",
                reason=act.reason,
                state_summary=act.state_summary,
                plan_progress=list(state.plan_progress),
                verdict=act.verdict,
                completion_claim=act.completion_claim,
            )
            if self.step_screenshots:
                try:
                    path = f"{self.screenshot_dir}/{self.screenshot_prefix}_step{step.seq}.png"
                    self.adapter.screenshot(path)
                    step.screenshot_path = path
                except Exception:
                    pass
            self._emit_step(step, state)
            return {
                "current_action": act,
                "action_history": [*state.action_history, step],
                "agent_verdict": act.verdict,
                "completion_claim": act.completion_claim or (act.verdict or "").lower(),
                "agent_evidence": act.evidence,
                "agent_evidence_refs": [r.model_dump() for r in act.evidence_refs],
                "screenshots": list(state.screenshots),
            }

        step = RunStep(
            seq=state.steps_taken + 1,
            action=act.action,
            element_id=act.element_id,
            target_element_id=act.target_element_id,
            observation_id=act.observation_id,
            action_data={
                "x": act.x,
                "y": act.y,
                "path": [point.model_dump() for point in act.path],
            } if act.action in ("click_at", "drag_path") else {},
            text=act.text,
            url=state.page_snapshot.url if state.page_snapshot else "",
            status="ok",
            reason=act.reason,
            state_summary=act.state_summary,
            plan_progress=list(state.plan_progress),
            dialogs=list(state.page_snapshot.dialogs) if state.page_snapshot else [],
        )

        # recovery iteration：无论成功失败，都回到「重新 Observe + 重新 Decide」。
        # 绝不盲重试同一动作——QA 场景里重复点击/提交可能产生真实副作用
        try:
            if self.step_screenshots:
                try:
                    path = f"{self.screenshot_dir}/{self.screenshot_prefix}_step{step.seq}.png"
                    self.adapter.screenshot(path)
                    step.screenshot_path = path
                except Exception:
                    pass
            self._execute(act, state, step)
            self._emit_step(step, state)
            return {
                "current_action": None,
                "action_history": [*state.action_history, step],
                "steps_taken": state.steps_taken + 1,
                "screenshots": list(state.screenshots),
                "consecutive_failures": 0,  # 成功后清零（单步语义）
            }
        except Exception as e:
            self._set_phase("recovering")
            state.retry_count += 1
            err = f"{type(e).__name__}: {e}"
            # 失败信息增强：异常类型 + 元素上下文 + 当前 URL，供 LLM 下一轮换策略
            elem_ctx = self._describe_element(state, act)
            step.status = "retried"
            step.reason = (
                f"{act.reason} | 失败：{err}"
                + (f" | 元素：{elem_ctx}" if elem_ctx else "")
                + f" | URL: {step.url}"
            )
            self._emit_step(step, state)
            return {
                "current_action": None,
                "action_history": [*state.action_history, step],
                "retry_count": state.retry_count,
                "consecutive_failures": state.consecutive_failures + 1,
                "screenshots": list(state.screenshots),
            }

    def _describe_element(self, state: AgentState, act: Action) -> str:
        """失败时的元素上下文：从当前快照找回元素描述（tag + text/placeholder）。

        Args:
            state: 当前测试执行的 Agent 状态。
            act: 最近执行的动作名称。

        Returns:
            处理得到的文本。
        """
        if act.element_id is None or state.page_snapshot is None:
            return ""
        for el in state.page_snapshot.elements:
            if el.index == act.element_id:
                label = el.text or el.placeholder or el.parent_text
                return f"{el.tag}" + (f" {el.type}" if el.type else "") + (
                    f" '{label[:40]}'" if label else ""
                )
        return f"id={act.element_id}（当前快照中已不存在）"

    def _emit_step(self, step: RunStep, state: AgentState) -> None:
        """每步实时回调（落库 → 前端轮询可见执行过程）。

        Args:
            step: 当前执行步骤。
            state: 当前测试执行的 Agent 状态。

        Returns:
            无返回值。
        """
        if self.on_step is not None:
            try:
                self.on_step(step, state)
            except Exception:
                pass

    # ── 节点：评估（final gate：硬断言否决 + Agent 语义结论）──
    def _evaluate(self, state: AgentState) -> dict:
        """评估节点：跑 final gate（硬断言否决+语义结论+视觉融合）。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的结构化数据。
        """
        self._set_phase("verifying")
        self.final_gate.evaluate(state)
        return {
            "test_status": state.test_status,
            "fail_reason": state.fail_reason,
            "assertion_results": state.assertion_results,
            "agent_verdict": state.agent_verdict,
            "agent_evidence": state.agent_evidence,
            "visual_verdict": state.visual_verdict,
            "failure_code": state.failure_code,
            "judgment": state.judgment,
            "llm_calls": state.llm_calls,
            "dom_calls": state.dom_calls,
            "visual_calls": state.visual_calls,
            "input_tokens": state.input_tokens,
            "output_tokens": state.output_tokens,
            "model_latency_ms": state.model_latency_ms,
            "decision_mode": state.decision_mode,
            "decision_model_failures": state.decision_model_failures,
            "decision_model_error": state.decision_model_error,
            "plan_progress": state.plan_progress,
            "replans": state.replans,
        }

    # ── 条件路由 ──────────────────────────────────────
    def _route_after_observe(self, state: AgentState) -> str:
        """观察后路由：状态非 running 则结束，否则进入决策。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的文本。
        """
        return "end" if state.test_status != "running" else "decide"

    def _route_after_act(self, state: AgentState) -> str:
        """执行后路由：finish 进评估，失败回观察，否则继续循环。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的文本。
        """
        if state.test_status != "running":
            return "end"
        if state.current_action is not None and state.current_action.action == "finish":
            return "evaluate"
        return "observe"

    # ── 执行层（动作分发，Playwright 只做确定性执行）──
    def _execute(self, act: Action, state: AgentState, step: RunStep) -> None:
        """动作分发：把 Action 映射到 adapter 的确定性执行方法。

        Args:
            act: 最近执行的动作名称。
            state: 当前测试执行的 Agent 状态。
            step: 当前执行步骤。

        Returns:
            无返回值。
        """
        self.action_executor.execute(act, state, step)

    def _save_scene(self, state: AgentState, tag: str) -> None:
        """护栏触顶或异常时保存现场，截图失败不影响状态收尾。

        Args:
            state: 当前测试执行的 Agent 状态。
            tag: 目标页面元素的标签名。

        Returns:
            无返回值。
        """
        try:
            path = f"screenshots/run_fail_{tag}.png"
            self.adapter.screenshot(path)
            state.screenshots.append(path)
        except Exception:
            pass

    @staticmethod
    def _stop(state: AgentState, status: str, reason: str) -> None:
        """设置运行终态与对应原因。

        Args:
            state: 当前测试执行的 Agent 状态。
            status: 运行状态或查询使用的状态筛选值。
            reason: 当前状态或判断的原因。

        Returns:
            无返回值。
        """
        state.test_status = status
        state.fail_reason = reason

    def _set_phase(self, phase: str) -> None:
        """向持久化层报告运行阶段；阶段上报失败不得打断测试。

        Args:
            phase: 测试执行当前阶段。

        Returns:
            无返回值。
        """
        if self.on_phase is not None:
            try:
                self.on_phase(phase)
            except Exception:
                pass
