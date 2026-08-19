"""QA Runtime：基于 LangGraph 的 Agent 编排层（架构定稿：语义理解贯穿 Loop）。

核心模型：LLM 的语义理解贯穿整个 Agent Loop——每轮显式输出
state_summary / plan_progress，维护对测试状态的持续认识；finish 只是
「停止浏览器操作」，verdict（PASS/FAIL/REVIEW）是贯穿流程的语义结论。
硬断言只在最终结果上拥有不可推翻的否决权。

循环图：

    START → observe ──(护栏 OK)──> decide ──> act ──(继续)──> observe（循环）
              │                       │          │
              └─(护栏触顶→REVIEW)─END └─(失败)──> observe（re-plan）
                                         │
                                         └─(finish+verdict)──> evaluate ──> END

护栏（任一触顶 → 自动 REVIEW + 保存现场）：
    max_steps=25 / max_retries_per_step=3 / max_llm_calls=30 / timeout_seconds=120

final gate 判定表：
    硬断言任一失败 → FAIL（LLM 不可推翻）
    硬断言无失败   → 采用 Agent 语义结论：PASS / FAIL / REVIEW
"""
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from langgraph.graph import END, START, StateGraph

from backend.browser_adapter import BrowserAdapter
from backend.contracts import Action, Assertion, PageSnapshot, PlanStep

# ── 护栏 ──────────────────────────────────────────────
MAX_STEPS = 25
MAX_RETRIES_PER_STEP = 3
MAX_LLM_CALLS = 30
TIMEOUT_SECONDS = 120

# 决策函数签名：PageSnapshot + goal + 运行状态 → 下一步 Action（None = 决策失败）
DecideFn = Callable[[PageSnapshot, str, "AgentState"], Optional[Action]]

# 每步回调：实时落库（前端轮询可见），签名 on_step(step, state)
StepCallback = Callable[["RunStep", "AgentState"], None]

# 单次 run 的节点调用上限（循环步数 × 每步节点数，留裕量）
RECURSION_LIMIT = 300


@dataclass
class RunStep:
    """逐步记录：一步 Action + 语义状态 + 结果（对应 run_steps 表雏形）。"""
    seq: int
    action: str
    element_id: Optional[int]
    target_element_id: Optional[int] = None  # drag 的目标元素
    text: Optional[str] = None
    url: str = ""
    status: str = "ok"  # ok / retried / error
    reason: str = ""
    state_summary: str = ""                 # 该步 LLM 对页面状态的理解
    plan_progress: list[PlanStep] = field(default_factory=list)  # 该步子目标进展
    verdict: Optional[str] = None           # 仅 finish 步有（Agent 语义结论）
    dialogs: list[dict] = field(default_factory=list)  # 该步观察到的弹窗（alert 等）


@dataclass
class AgentState:
    """运行状态（契约 §3.3 AgentState 的 LangGraph State 映射，MVP 用 dataclass）。"""
    goal: str
    assertions: list[Assertion] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)          # 子目标（从 plan_progress 提炼）
    plan_progress: list[PlanStep] = field(default_factory=list)  # 每轮最新进展
    replans: list[dict] = field(default_factory=list)      # replan 历史（仅明确新证据）
    page_snapshot: Optional[PageSnapshot] = None           # 当前快照
    current_action: Optional[Action] = None                # decide 产物，act 消费
    action_history: list[RunStep] = field(default_factory=list)
    observations: list[PageSnapshot] = field(default_factory=list)
    retry_count: int = 0
    consecutive_failures: int = 0  # 连续失败计数（成功后清零；护栏按单步语义检查）
    last_fingerprint: str = ""     # 页面停滞检测：上轮归一化指纹
    stall_count: int = 0           # 连续观察无变化次数
    initial_summary: str = ""      # 初始状态锚点（第一次观察摘要，供变化判断对比）
    initial_screenshot: str = ""   # 初始截图 base64（视觉裁决的前后对比用）
    llm_calls: int = 0
    screenshots: list[str] = field(default_factory=list)
    steps_taken: int = 0
    started_at: float = field(default_factory=time.monotonic)
    test_status: str = "running"  # running / passed / failed / error / review
    fail_reason: str = ""
    agent_verdict: Optional[str] = None     # Agent 贯穿流程的语义结论（finish 时定稿）
    agent_evidence: list[str] = field(default_factory=list)
    agent_evidence_refs: list = field(default_factory=list)  # 结构化证据引用（EvidenceRef）
    visual_verdict: Optional[dict] = None  # 视觉独立裁决结果 {verdict, reason, evidence}
    assertion_results: list[tuple] = field(default_factory=list)  # (Assertion, bool) 硬断言

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at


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
    ):
        self.adapter = adapter
        self.decide_fn = decide_fn
        self.max_steps = max_steps
        self.timeout_seconds = timeout_seconds
        # 每步截图（Artifacts：每一步的执行证据）
        self.step_screenshots = step_screenshots
        self.screenshot_dir = screenshot_dir
        self.screenshot_prefix = screenshot_prefix
        # 每步回调：实时落库（前端实时展示执行过程）
        self.on_step = on_step
        # 视觉裁决器：默认按 env 配置（VISION_*）；None 表示关闭/未配置
        if vision_evaluator is False:
            self.vision_evaluator = None
        elif vision_evaluator is not None:
            self.vision_evaluator = vision_evaluator
        else:
            from backend.llm import evaluate_visual, vision_enabled
            self.vision_evaluator = evaluate_visual if vision_enabled() else None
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
        # LangGraph 1.x invoke 返回 dict 表示，转回 AgentState（脚本按属性访问）
        return result if isinstance(result, AgentState) else AgentState(**result)

    # ── 节点：观察（含护栏 → 自动 REVIEW）─────────────
    def _observe(self, state: AgentState) -> dict:
        # 护栏检查：任一触顶 → 无法得出结论 → 自动 REVIEW + 保存现场
        # 注意：LangGraph 1.x 节点内 mutate 不写回，必须显式返回 updates
        for guard_hit, reason in self._guards(state):
            self._stop(state, "review", reason)
            self._save_scene(state, guard_hit)
            return {"test_status": state.test_status, "fail_reason": state.fail_reason,
                    "screenshots": list(state.screenshots)}

        snap = self.adapter.observe()
        # Observation ID（1 起递增）：证据引用用它锚定事实来源（index 瞬态，
        # 但 (observation_id, element index) 永久可追溯）
        snap = snap.model_copy(
            update={"observation_id": len(state.observations) + 1}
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
        # 排除动画/时间戳类动态噪声；连续不变 → 判定停滞（nudge 换策略）
        fp = self._fingerprint(snap)
        if fp == state.last_fingerprint:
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
        act = self.decide_fn(state.page_snapshot, state.goal, state)
        # decide_fn 可能直接 mutate state（如 llm_calls += 1），
        # LangGraph 不写回 mutate，这里显式回写计数
        if act is None:
            # 决策失败（LLM 与规则回退均不可用）→ 计数后重试（护栏兜底）
            return {
                "current_action": None,
                "llm_calls": state.llm_calls,
                "retry_count": state.retry_count + 1,
                "consecutive_failures": state.consecutive_failures + 1,
            }
        # 每轮语义状态流转：plan_progress 更新、replan 记录
        updates: dict = {
            "current_action": act,
            "llm_calls": state.llm_calls,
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
        act = state.current_action
        if act is None:
            # 决策失败 → 路由回 observe 重新观察（护栏兜底）
            return {}

        if act.action == "finish":
            # finish = 终止浏览器操作；verdict = Agent 语义结论（定稿）。
            # finish 也作为轨迹中的一步记录（含语义状态 + 截图 + verdict），
            # 保证执行流程有完整的收尾段，而不是悄悄结束。
            step = RunStep(
                seq=state.steps_taken + 1,
                action="finish",
                element_id=None,
                text=None,
                url=state.page_snapshot.url if state.page_snapshot else "",
                status="ok",
                reason=act.reason,
                state_summary=act.state_summary,
                plan_progress=list(state.plan_progress),
                verdict=act.verdict,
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
                "agent_evidence": act.evidence,
                "agent_evidence_refs": [r.model_dump() for r in act.evidence_refs],
                "screenshots": list(state.screenshots),
            }

        step = RunStep(
            seq=state.steps_taken + 1,
            action=act.action,
            element_id=act.element_id,
            target_element_id=act.target_element_id,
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
        self._final_gate(state)
        return {
            "test_status": state.test_status,
            "fail_reason": state.fail_reason,
            "assertion_results": state.assertion_results,
            "agent_verdict": state.agent_verdict,
            "agent_evidence": state.agent_evidence,
            "visual_verdict": state.visual_verdict,
            "plan_progress": state.plan_progress,
            "replans": state.replans,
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
            if act.dialog_response:
                a.set_dialog_policy(act.dialog_response)
            a.click(act.element_id)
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
        elif act.action == "right_click":
            a.right_click(act.element_id)
        elif act.action == "scroll":
            a.scroll(act.text or "down")
        elif act.action == "wait":
            a.wait(int(act.text or 500))

    # ── final gate：硬断言否决权 + Agent 语义结论 ───────
    # 判定表：
    #   硬断言任一失败 → FAIL（LLM 不可推翻）
    #   硬断言无失败   → Agent verdict: PASS→passed / FAIL→failed / REVIEW→review
    def _final_gate(self, state: AgentState) -> None:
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

        failed = [x for x, ok in results if not ok]
        if failed:
            # 硬断言失败 → FAIL，Agent 语义结论无权改判
            self._stop(
                state, "failed",
                f"确定性断言失败：{len(failed)}/{len(results)} 未通过 "
                f"({[x.kind + ':' + x.target for x in failed]})",
            )
            return

        # 结构化证据溯源核验：LLM 的语义结论必须落脚到真实 Observation
        # （引用必须存在且真实——核验 provenance，不核验自然语言转述）
        grounded, why = self._verify_evidence_refs(state)
        verdict = state.agent_verdict
        if verdict in ("PASS", "FAIL") and grounded:
            # 视觉独立裁决（若配置）：截图给视觉模型判断，与文本结论融合——
            # 一致采用；冲突/不确定 → REVIEW。文本对空间/布局类状态可能不可靠。
            visual = None
            if self.vision_evaluator is not None:
                try:
                    final_img = self.adapter.screenshot_base64()
                    # 前后对比：初始 + 最终两张截图（交换/布局类判断需要对比）
                    images = ([state.initial_screenshot] if state.initial_screenshot else [])
                    if final_img != state.initial_screenshot:
                        images.append(final_img)
                    # 断言结果摘要（验证通道的期望态）
                    assertion_context = "；".join(
                        f"{a.kind}:{a.target}={'PASS' if ok else 'FAIL'}"
                        for a, ok in state.assertion_results
                    ) or "（无硬断言）"
                    visual = self.vision_evaluator(
                        images, state.goal, verdict, assertion_context=assertion_context
                    )
                except Exception:
                    visual = None
            if visual is not None:
                state.visual_verdict = visual
                vv = visual.get("verdict")
                if verdict == "PASS" and vv == "PASS":
                    self._stop(
                        state, "passed",
                        "文本与视觉一致判定 PASS" + ("，硬断言全过" if results else "（无硬断言）"),
                    )
                    return
                if verdict == "FAIL" and vv == "FAIL":
                    self._stop(state, "failed",
                               f"文本与视觉一致判定 FAIL：{visual.get('reason', '')[:60]}")
                    return
                # 冲突 / 任一 REVIEW
                self._stop(
                    state, "review",
                    f"文本判定 {verdict} 与视觉判定 {vv} 不一致，需人工确认"
                    f"（视觉理由：{visual.get('reason', '')[:60]}）",
                )
                return
            # 视觉不可用/失败 → 采用文本结论（现状行为）
            if verdict == "PASS":
                # 归一化：PASS 语义 = 全部子目标达成（LLM 偶发漏标 in_progress 时兜底）
                state.plan_progress = [
                    PlanStep(step=p.step, status="completed", evidence=p.evidence)
                    if p.status in ("in_progress", "pending") else p
                    for p in state.plan_progress
                ]
                self._stop(
                    state, "passed",
                    "Agent 语义判定 PASS" + ("，硬断言全过" if results else "（无硬断言）"),
                )
            else:
                self._stop(state, "failed", f"Agent 语义判定 FAIL：{why or '证据已核验'}")
        else:
            # REVIEW verdict / 未 grounded / 防御性兜底
            if verdict == "REVIEW":
                reason = "Agent 自报不确定（证据不足），需人工确认"
            elif verdict is None:
                reason = "Agent 未给出语义结论，需人工确认"
            else:
                reason = f"Agent 语义结论（{verdict}）缺乏有效证据引用：{why}"
            self._stop(state, "review", reason)

    def _verify_evidence_refs(self, state: AgentState) -> tuple[bool, str]:
        """证据溯源核验：引用必须指向真实存在的 Observation 事实。

        核验的是 provenance（来源是否存在），不是 claim 的自然语言内容。
        """
        refs = state.agent_evidence_refs
        if not refs:
            return False, "未提供任何证据引用（evidence_refs 为空）"
        for ref in refs:
            oid = ref.get("observation_id")
            if not isinstance(oid, int) or not (1 <= oid <= len(state.observations)):
                return False, f"引用的 Observation #{oid} 不存在（共 {len(state.observations)} 次观察）"
            snap = state.observations[oid - 1]
            stype = ref.get("source_type")
            if stype in ("url", "title", "body"):
                continue  # 该观察的 URL/标题/正文统计为真实采集，引用即有效
            if stype == "element":
                sid = ref.get("source_id")
                if not any(e.index == sid for e in snap.elements):
                    return False, f"Observation #{oid} 中不存在 element {sid}"
            else:
                return False, f"未知证据类型 {stype!r}"
        return True, "引用全部有效"

    # ── 现场保存（触顶/异常时留证：截图 + 失败原因）────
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
