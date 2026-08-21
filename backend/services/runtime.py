"""QA Runtime：基于 LangGraph 的 Agent 编排层。

行动模型每轮维护 state_summary / plan_progress；finish 只停止操作并提交
completion_claim。最终 PASS/FAIL/REVIEW 由新上下文中的独立语义裁决、
可选视觉裁决和确定性校验共同决定。

循环图：

    START → observe ──(护栏 OK)──> decide ──> act ──(继续)──> observe（循环）
              │                       │          │
              └─(护栏触顶→REVIEW)─END └─(失败)──> observe（re-plan）
                                         │
                                         └─(finish+claim)────> evaluate ──> END

护栏（任一触顶 → 自动 REVIEW + 保存现场）：
    max_steps=25 / max_retries_per_step=3 / max_llm_calls=30 / timeout_seconds=120

final gate 判定表由 backend.reasoning.judgment.VerdictEngine 集中维护。
"""
from typing import Optional

from langgraph.graph import END, START, StateGraph

from backend.infra.browser_adapter import BrowserAdapter
from backend.domain.contracts import Action, Assertion, PageSnapshot
from backend.services.evaluation import FinalGateMixin
from backend.domain.state import AgentState, DecideFn, RunStep, StepCallback

# ── 护栏 ──────────────────────────────────────────────
MAX_STEPS = 25
MAX_RETRIES_PER_STEP = 3
MAX_LLM_CALLS = 30
TIMEOUT_SECONDS = 120

# 单次 run 的节点调用上限（循环步数 × 每步节点数，留裕量）
RECURSION_LIMIT = 300


class StaleObservationError(RuntimeError):
    """A coordinate action targeted a screenshot that is no longer current."""


class QARuntime(FinalGateMixin):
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
    ):
        """初始化运行时：装配 adapter/决策函数/护栏参数/回调，并构建 LangGraph 图。"""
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
        self.graph = self._build_graph()

    # ── 图构建（Observe→Decide→Act→Evaluate 循环图）──
    def _build_graph(self) -> StateGraph:
        """构建 observe→decide→act→evaluate 循环状态图并编译。"""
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
        """测试入口：导航到目标页后跑状态机循环，返回最终 AgentState。"""
        state = AgentState(goal=goal, assertions=assertions or [])
        self._set_phase("opening")
        try:
            self.adapter.navigate(start_url)
        except Exception as e:
            self._stop(state, "error", f"初始导航失败：{type(e).__name__}: {e}")
            state.failure_code = "GOAL_NOT_MET"
            state.judgment = {
                "status": "error",
                "failure_code": state.failure_code,
                "reason": state.fail_reason,
            }
            return state
        result = self.graph.invoke(state, config={"recursion_limit": RECURSION_LIMIT})
        # LangGraph 1.x invoke 返回 dict 表示，转回 AgentState（脚本按属性访问）
        return result if isinstance(result, AgentState) else AgentState(**result)

    # ── 节点：观察（含护栏 → 自动 REVIEW）─────────────
    def _observe(self, state: AgentState) -> dict:
        """观察节点：护栏检查→枚举页面快照→计算差分/停滞→生成初始锚点。"""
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

        snap = self.adapter.observe()
        # Observation ID（1 起递增）：证据引用用它锚定事实来源（index 瞬态，
        # 但 (observation_id, element index) 永久可追溯）
        snap = snap.model_copy(
            update={
                "observation_id": len(state.observations) + 1,
                "screenshot_ref": f"observation-{len(state.observations) + 1}",
            }
        )
        # 初始状态锚点：第一次观察时生成摘要，后续每轮随 prompt 提供——
        # 判断「相对初始状态的变化」（拖拽交换/排序/内容增减）不能凭 LLM 记忆
        initial_summary = state.initial_summary
        if not initial_summary:
            elems = "; ".join(
                f"[{e.index}]{e.tag}={e.text[:30]}" for e in snap.elements[:30] if e.text
            )
            initial_summary = (
                f"URL: {snap.url}；标题: {snap.title}；正文前 200 字: {snap.body_text[:200]}；"
                f"元素: {elems}"
            )
        # 初始截图（视觉裁决前后对比的锚点）
        initial_screenshot = state.initial_screenshot
        if not initial_screenshot:
            try:
                initial_screenshot = self.adapter.screenshot_base64()
            except Exception:
                initial_screenshot = ""
        # 观察差分：相对上一轮观察的客观变化（元素数/正文长度增减）——
        # 判断「滚动是否触发新内容」等动态加载场景时，以该数值为准而非凭记忆。
        # 注意用全文长度（page_info.text_len），body_text 有 3000 字符截断，
        # 截断后长度不变会导致 text_delta 恒 0 的假象。
        if state.page_snapshot is not None:
            prev_info = state.page_snapshot.page_info or {}
            prev_body = state.page_snapshot.body_text or ""
            delta = {
                "elements_delta": len(snap.elements) - len(state.page_snapshot.elements),
                "text_delta": (snap.page_info or {}).get("text_len", 0)
                - prev_info.get("text_len", 0),
                # 正文内容变化（长度可能相同，如拖拽交换 A/B 顺序）
                "text_changed": (snap.body_text or "") != prev_body,
            }
            snap = snap.model_copy(
                update={"page_info": {**(snap.page_info or {}), "delta": delta}}
            )
        # 停滞检测：归一化指纹（URL + 交互元素摘要 + 正文摘要 + 弹窗），
        # 排除动画/时间戳类动态噪声；连续不变 → 判定停滞（nudge 换策略）。
        # 例外：上一动作是 scroll 且页面仍有剩余视口（viewports_below>0）时，
        # 视口移动而 DOM 不变是正常的滚动探索（静态大页面），不算停滞——
        # 否则假停滞会把任务切到 visual 模式，每轮消耗一次视觉预算直至耗尽。
        fp = self._fingerprint(snap)
        prev_action = state.action_history[-1].action if state.action_history else None
        if fp == state.last_fingerprint:
            if prev_action == "scroll" and (snap.page_info or {}).get("viewports_below", 0) > 0:
                stall = 0
            else:
                stall = state.stall_count + 1
        else:
            stall = 0
        return {
            "page_snapshot": snap,
            "observations": [*state.observations, snap],
            "last_fingerprint": fp,
            "stall_count": stall,
            "initial_summary": initial_summary,
            "initial_screenshot": initial_screenshot,
        }

    @staticmethod
    def _fingerprint(snap: PageSnapshot) -> str:
        """计算页面归一化指纹（URL+元素+正文+弹窗），用于停滞检测。"""
        import hashlib
        parts = [snap.url]
        for el in snap.elements[:200]:
            parts.append(f"{el.tag}:{el.type}:{el.text[:20]}:{el.checked}")
        parts.append(snap.body_text[:500])
        parts.append("|".join(d.get("type", "") + d.get("message", "")[:40]
                              for d in snap.dialogs))
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    def _guards(self, state: AgentState):
        """护栏检查：返回触顶的 (tag, 原因) 列表。"""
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
        """决策节点：调 decide_fn 产出下一步 Action，回写语义状态与进展。"""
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
        """执行节点：分发动作到 adapter；失败则回观察重新决策（不盲重试）。"""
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
        # （重复下单/重复删除），失败后必须带着失败信息重新观察、重新决策。
        try:
            # 每步截图（动作前）：截图 = 这一步「决策时看到的画面」，
            # 与 state_summary/💭判断对齐（看到什么 → 判断什么 → 做什么）。
            # 动作效果由下一步的截图展示，最后状态由 final 截图展示。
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
        """失败时的元素上下文：从当前快照找回元素描述（tag + text/placeholder）。"""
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
        """每步实时回调（落库 → 前端轮询可见执行过程）。"""
        if self.on_step is not None:
            try:
                self.on_step(step, state)
            except Exception:
                pass

    # ── 节点：评估（final gate：硬断言否决 + Agent 语义结论）──
    def _evaluate(self, state: AgentState) -> dict:
        """评估节点：跑 final gate（硬断言否决+语义结论+视觉融合）。"""
        self._set_phase("verifying")
        self._final_gate(state)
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
        """观察后路由：状态非 running 则结束，否则进入决策。"""
        return "end" if state.test_status != "running" else "decide"

    def _route_after_act(self, state: AgentState) -> str:
        """执行后路由：finish 进评估，失败回观察，否则继续循环。"""
        if state.test_status != "running":
            return "end"
        if state.current_action is not None and state.current_action.action == "finish":
            return "evaluate"
        return "observe"

    # ── 执行层（动作分发，Playwright 只做确定性执行）──
    def _execute(self, act: Action, state: AgentState, step: RunStep) -> None:
        """动作分发：把 Action 映射到 adapter 的确定性执行方法。"""
        a = self.adapter
        if act.action in ("click_at", "drag_path"):
            current_observation = (
                state.page_snapshot.observation_id if state.page_snapshot is not None else None
            )
            if act.observation_id != current_observation:
                raise StaleObservationError(
                    f"观察已变化：动作引用 {act.observation_id}，当前为 {current_observation}"
                )
        if act.action == "navigate":
            a.navigate(act.text or "/")
        elif act.action == "click":
            if act.dialog_response:
                a.set_dialog_policy(act.dialog_response)
            a.click(act.element_id)
        elif act.action == "click_at":
            a.click_at(act.x, act.y)
        elif act.action == "input":
            a.input(act.element_id, act.text or "")
        elif act.action == "press":
            a.press(act.text or "Enter", element_id=act.element_id)
        elif act.action == "hover":
            a.hover(act.element_id)
        elif act.action == "dblclick":
            a.dblclick(act.element_id)
        elif act.action == "select":
            a.select_option(act.element_id, act.text or "")
        elif act.action == "upload":
            a.upload(act.element_id, act.text or "")
        elif act.action == "drag":
            a.drag(act.element_id, act.target_element_id)
        elif act.action == "drag_path":
            a.drag_path([point.model_dump() for point in act.path])
        elif act.action == "right_click":
            a.right_click(act.element_id)
        elif act.action == "scroll":
            a.scroll(act.text or "down")
        elif act.action == "wait":
            a.wait(int(act.text or 500))

    def _set_phase(self, phase: str) -> None:
        """向持久化层报告运行阶段；阶段上报失败不得打断测试。"""
        if self.on_phase is not None:
            try:
                self.on_phase(phase)
            except Exception:
                pass
