"""Independent final gate: deterministic checks, evidence, semantic and visual judgment."""
import time
from backend.domain.contracts import EvidenceRef
from backend.domain.state import AgentState
from backend.reasoning.evidence import EvidenceLedger
from backend.reasoning.judgment import SemanticJudgment, VerdictEngine, VisualJudgment

# 判断用执行过程摘要的动作中文名（仅展示，不携带 Agent 的结论性声明）
_ACTION_NAMES = {
    "navigate": "打开页面", "click": "点击", "click_at": "点击坐标", "input": "输入",
    "press": "按键", "hover": "悬停", "dblclick": "双击", "select": "选择", "upload": "上传",
    "drag": "拖动", "drag_path": "路径拖动", "scroll": "滚动", "wait": "等待", "finish": "结束",
}


def _execution_trace(state: AgentState, max_steps: int = 40) -> str:
    """从不可变动作记录生成最终判断可见的执行过程摘要。

    只描述客观发生的动作（做什么、附注、页面 URL 变化），
    不含 Agent 的结论性声明（finish 的理由/verdict），保持独立判断。

    Args:
        state: 当前测试执行的 Agent 状态。
        max_steps: 允许执行的最大动作步数。

    Returns:
        处理得到的文本。
    """
    steps = state.action_history
    if not steps:
        return ""
    if len(steps) > max_steps:
        half = max_steps // 2
        head, tail = steps[:half], steps[-half:]
        skipped = len(steps) - len(head) - len(tail)
        shown: list = [*head, None, *tail]
    else:
        shown = list(steps)
    lines = []
    last_url = ""
    for step in shown:
        if step is None:
            lines.append(f"…中间省略 {skipped} 步…")
            continue
        action = _ACTION_NAMES.get(step.action, step.action)
        note = ""
        if step.action != "finish":
            note = step.text or step.reason or ""
        suffix = f"（{note}）" if note else ""
        retry = " ↻" if step.status == "retried" else ""
        line = f"{step.seq}. {action}{suffix}{retry}"
        if step.url and step.url != last_url:
            line += f" → {step.url}"
            last_url = step.url
        lines.append(line)
    return "；".join(lines)


class FinalGate:
    """独立于行动规划器的最终裁决 Module。"""

    def __init__(self, adapter, semantic_evaluator, vision_evaluator=None,
                 max_visual_calls: int = 6):
        """装配浏览器事实源与相互独立的语义、视觉裁决器。

        Args:
            adapter: 浏览器或持久化适配器。
            semantic_evaluator: 独立语义裁决函数。
            vision_evaluator: 可选的独立视觉裁决函数。
            max_visual_calls: 最终裁决允许的视觉调用上限。
        """
        self.adapter = adapter
        self.semantic_evaluator = semantic_evaluator
        self.vision_evaluator = vision_evaluator
        self.max_visual_calls = max_visual_calls

    def evaluate(self, state: AgentState) -> None:
        """执行最终融合判定并原位更新 Agent 状态。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            无返回值。
        """
        self._final_gate(state)

    def _final_gate(self, state: AgentState) -> None:
        """final gate：硬断言否决→证据溯源→视觉融合→定最终状态。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            无返回值。
        """
        a = self.adapter
        results: list[tuple] = []
        for asrt in state.assertions:
            if asrt.kind == "url_contains":
                ok = a.assert_url_contains(asrt.target)
            elif asrt.kind == "text_visible":
                ok = a.assert_text_visible(asrt.target)
            elif asrt.kind == "element_visible":
                # element_visible 的 target 是 CSS selector（代码级确定性校验）。
                # 老快照仍可能带 role/name，继续兼容读取。
                if asrt.target:
                    ok = a.assert_element_visible(asrt.target)
                else:
                    ok = a.assert_element_visible(asrt.role or "", asrt.name or "")
            else:
                ok = False
            results.append((asrt, ok))
        state.assertion_results = results

        failed = [x for x, ok in results if not ok]
        refs = []
        invalid_ref_data = False
        for raw in state.agent_evidence_refs:
            try:
                refs.append(raw if isinstance(raw, EvidenceRef) else EvidenceRef(**raw))
            except Exception:
                invalid_ref_data = True
        resolution = EvidenceLedger(state.observations).resolve(refs)
        evidence_valid = resolution.all_valid and not invalid_ref_data
        assertion_context = "；".join(
            f"{item.kind}:{item.target}={'PASS' if ok else 'FAIL'}"
            for item, ok in state.assertion_results
        ) or "（无确定性校验）"

        semantic = None
        semantic_error = False
        if not failed:
            try:
                if state.llm_calls >= 30:
                    raise RuntimeError("模型调用护栏已触顶")
                state.llm_calls += 1
                state.dom_calls += 1
                def record_agent_telemetry(item):
                    """累计语义裁决模型的 token 与延迟指标。

                    Args:
                        item: 当前处理的集合元素。

                    Returns:
                        无返回值。
                    """
                    state.input_tokens += int(getattr(item, "input_tokens", 0) or 0)
                    state.output_tokens += int(getattr(item, "output_tokens", 0) or 0)
                    state.model_latency_ms += int(getattr(item, "latency_ms", 0) or 0)
                before_latency = state.model_latency_ms
                started_call = time.monotonic()
                try:
                    semantic = self.semantic_evaluator(
                        goal=state.goal,
                        facts=resolution.facts,
                        assertion_context=assertion_context,
                        plan_progress=state.plan_progress,
                        execution_trace=_execution_trace(state),
                        telemetry_sink=record_agent_telemetry,
                    )
                finally:
                    if state.model_latency_ms == before_latency:
                        state.model_latency_ms += round((time.monotonic() - started_call) * 1000)
                if isinstance(semantic, dict):
                    semantic = SemanticJudgment(**semantic)
            except Exception:
                semantic_error = True
        if semantic is not None:
            available_fact_ids = {fact.fact_id for fact in resolution.facts}
            cited_fact_ids = set(semantic.fact_ids)
            evidence_valid = (
                evidence_valid
                and bool(cited_fact_ids)
                and cited_fact_ids.issubset(available_fact_ids)
            )

        visual = None
        visual_error = False
        visual_budget = getattr(self, "max_visual_calls", 6)
        can_call_visual = (
            state.spatial_required
            and self.vision_evaluator is not None
            and state.visual_calls < visual_budget
            and state.llm_calls < 30
        )
        if can_call_visual and not failed:
            try:
                state.visual_calls += 1
                state.llm_calls += 1
                def record_visual_telemetry(item):
                    """累计视觉裁决模型的 token 与延迟指标。

                    Args:
                        item: 当前处理的集合元素。

                    Returns:
                        无返回值。
                    """
                    state.input_tokens += int(getattr(item, "input_tokens", 0) or 0)
                    state.output_tokens += int(getattr(item, "output_tokens", 0) or 0)
                    state.model_latency_ms += int(getattr(item, "latency_ms", 0) or 0)
                final_img = self.adapter.screenshot_base64()
                images = [state.initial_screenshot] if state.initial_screenshot else []
                if final_img != state.initial_screenshot:
                    images.append(final_img)
                before_latency = state.model_latency_ms
                started_call = time.monotonic()
                try:
                    visual = self.vision_evaluator(
                        images=images,
                        goal=state.goal,
                        assertion_context=assertion_context,
                        telemetry_sink=record_visual_telemetry,
                    )
                finally:
                    if state.model_latency_ms == before_latency:
                        state.model_latency_ms += round((time.monotonic() - started_call) * 1000)
                if isinstance(visual, dict):
                    visual = VisualJudgment(**visual)
            except Exception:
                visual = None
                visual_error = True
        state.visual_verdict = visual.model_dump() if visual is not None else None

        plan_conflict = False
        review_reason = None
        action_agrees = False
        if semantic is not None:
            # 执行过程对目标的结论（finish 时由 Agent 声明；旧记录回退到 agent verdict）
            completion_claim = state.completion_claim
            if not completion_claim and state.agent_verdict:
                completion_claim = "achieved" if state.agent_verdict == "PASS" else "blocked"
            if semantic.verdict == "PASS":
                action_agrees = completion_claim == "achieved"
            else:
                action_agrees = completion_claim == "blocked"
        if semantic is not None and state.plan_progress:
            if semantic.verdict == "PASS":
                incomplete_steps = [item for item in state.plan_progress if item.status != "completed"]
                plan_conflict = bool(incomplete_steps)
                if plan_conflict:
                    status_labels = {
                        "pending": "未开始",
                        "in_progress": "进行中",
                        "failed": "未完成",
                    }
                    details = [
                        f"{item.step}（{status_labels.get(item.status, item.status)}）"
                        for item in incomplete_steps
                    ]
                    summary = (
                        "机器判断测试已通过，但执行记录中仍有未完成步骤："
                        f"{'、'.join(details)}。请确认这些步骤是否属于测试目标的必要部分。"
                    )
                    review_reason = {
                        "code": "INCOMPLETE_STEPS",
                        "summary": summary,
                        "machine_verdict": semantic.verdict,
                        "machine_reason": semantic.reason,
                        "confidence": semantic.confidence,
                        "details": details,
                    }
            else:
                # 完成“检查结果”之类的步骤并不等于任务目标已完成。只有执行过程
                # 明确声称目标已完成、而独立机器判断为失败时，双方才真正冲突。
                plan_conflict = completion_claim == "achieved"
                if plan_conflict:
                    summary = (
                        "执行过程认为测试目标已经完成，但机器判断为失败："
                        f"{semantic.reason}。请根据页面证据确认最终结果。"
                    )
                    review_reason = {
                        "code": "ACTION_JUDGMENT_CONFLICT",
                        "summary": summary,
                        "machine_verdict": semantic.verdict,
                        "machine_reason": semantic.reason,
                        "confidence": semantic.confidence,
                        "details": ["执行过程：目标已完成", "机器判断：测试失败"],
                    }

        outcome = VerdictEngine().fuse(
            deterministic_passed=not failed,
            semantic=semantic,
            evidence_valid=evidence_valid,
            spatial_required=state.spatial_required,
            visual_available=can_call_visual,
            visual=visual,
            plan_conflict=plan_conflict,
            model_error=semantic_error or visual_error or bool(state.decision_model_error),
            action_agrees=action_agrees,
        )
        if failed:
            outcome.reason = (
                f"确定性校验失败：{len(failed)}/{len(results)} 未通过 "
                f"({[x.kind + ':' + x.target for x in failed]})"
            )
        elif state.decision_model_error:
            outcome.reason = state.decision_model_error
        elif plan_conflict and review_reason is not None and not (semantic_error or visual_error) and evidence_valid:
            # 判断冲突优先于置信度不足作为复核原因，让用户先看到分歧点
            outcome.reason = review_reason["summary"]
        state.failure_code = outcome.failure_code or ""
        state.judgment = outcome.model_dump(mode="json")
        state.judgment["facts"] = [fact.model_dump(mode="json") for fact in resolution.facts]
        state.judgment["invalid_evidence"] = resolution.invalid_references
        if state.decision_model_error:
            state.judgment["decision_model_error"] = state.decision_model_error
        if outcome.reason == (review_reason or {}).get("summary"):
            state.judgment["review_reason"] = review_reason
        self._stop(state, outcome.status, outcome.reason)

    def _verify_evidence_refs(self, state: AgentState) -> tuple[bool, str]:
        """证据溯源核验：引用必须指向真实存在的 Observation 事实。

        核验的是 provenance（来源是否存在），不是 claim 的自然语言内容。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            按函数约定排列的结果元组。
        """
        refs = []
        try:
            refs = [raw if isinstance(raw, EvidenceRef) else EvidenceRef(**raw)
                    for raw in state.agent_evidence_refs]
        except Exception as exc:
            return False, str(exc)
        result = EvidenceLedger(state.observations).resolve(refs)
        return result.all_valid, "；".join(result.invalid_references) or "引用全部有效"

    # ── 现场保存（触顶/异常时留证：截图 + 失败原因）────
    def _save_scene(self, state: AgentState, tag: str) -> None:
        """触顶/异常时保存现场截图留证。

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
        """设置最终状态与失败原因。

        Args:
            state: 当前测试执行的 Agent 状态。
            status: 运行状态或查询使用的状态筛选值。
            reason: 当前状态或判断的原因。

        Returns:
            无返回值。
        """
        state.test_status = status
        state.fail_reason = reason
