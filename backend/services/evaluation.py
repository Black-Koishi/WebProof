"""评估层（从 runtime.py 抽出）：final gate 硬断言否决 + 语义结论 + 证据溯源。

以 mixin 形式提供：QARuntime 继承 FinalGateMixin，self 引用（adapter / vision_evaluator）
保持不变——拆分是纯代码移动、零行为变化。
"""
from backend.domain.state import AgentState, PlanStep


class FinalGateMixin:
    """final gate：硬断言否决权 + Agent 语义结论 + 结构化证据溯源核验。"""

    # 判定表：
    #   硬断言任一失败 → FAIL（LLM 不可推翻）
    #   硬断言无失败   → Agent verdict: PASS→passed / FAIL→failed / REVIEW→review
    def _final_gate(self, state: AgentState) -> None:
        """final gate：硬断言否决→证据溯源→视觉融合→定最终状态。"""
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
        """触顶/异常时保存现场截图留证。"""
        try:
            path = f"screenshots/run_fail_{tag}.png"
            self.adapter.screenshot(path)
            state.screenshots.append(path)
        except Exception:
            pass

    @staticmethod
    def _stop(state: AgentState, status: str, reason: str) -> None:
        """设置最终状态与失败原因。"""
        state.test_status = status
        state.fail_reason = reason
