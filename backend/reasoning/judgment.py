"""对独立语义裁决与视觉裁决进行融合，生成最终执行结果。"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from backend.domain.output_language import ChineseNarrative


FailureCode = Literal[
    "GOAL_NOT_MET",
    "INSUFFICIENT_EVIDENCE",
    "VISUAL_CAPABILITY_REQUIRED",
    "MODEL_ERROR",
    "GUARD_EXHAUSTED",
    "ACTION_UNSUPPORTED",
    "DETERMINISTIC_CHECK_FAILED",
]


class SemanticJudgment(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    confidence: float = Field(ge=0, le=1)
    reason: ChineseNarrative
    fact_ids: list[str] = Field(default_factory=list)


class VisualJudgment(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    confidence: float = Field(ge=0, le=1)
    reason: ChineseNarrative
    evidence: list[ChineseNarrative] = Field(default_factory=list)


class VerdictOutcome(BaseModel):
    status: Literal["passed", "failed", "review"]
    failure_code: Optional[FailureCode] = None
    reason: str
    semantic: Optional[SemanticJudgment] = None
    visual: Optional[VisualJudgment] = None


class VerdictEngine:
    """在统一公开边界中实现完整、确定性的裁决融合表。"""

    def __init__(self, confidence_threshold: float = 0.75,
                 agreed_confidence_threshold: float = 0.6):
        """配置普通和执行过程一致时的自动结案置信度门槛。

        Args:
            confidence_threshold: 自动结案所需的最低置信度。
            agreed_confidence_threshold: 行动与裁决一致时采用的最低置信度。
        """
        self.confidence_threshold = confidence_threshold
        # 执行过程与独立机器判断方向一致时，可放宽自动结案所需的置信度
        # （执行完成 ↔ PASS、执行受阻 ↔ FAIL，双向一致说明两份独立证据相互印证）。
        self.agreed_confidence_threshold = agreed_confidence_threshold

    def fuse(
        self,
        *,
        deterministic_passed: bool,
        semantic: Optional[SemanticJudgment],
        evidence_valid: bool,
        spatial_required: bool = False,
        visual_available: bool = True,
        visual: Optional[VisualJudgment] = None,
        plan_conflict: bool = False,
        model_error: bool = False,
        action_agrees: bool = False,
    ) -> VerdictOutcome:
        """按固定优先级融合硬校验、证据、语义和视觉判断。

        Args:
            deterministic_passed: 全部确定性校验是否通过。
            semantic: 独立语义裁决结果。
            evidence_valid: 证据引用是否全部可以核验。
            spatial_required: 运行过程中是否识别到空间交互需求。
            visual_available: 本轮是否可以使用视觉裁决。
            visual: 视觉决策适配器或视觉判断结果。
            plan_conflict: 执行计划与机器判断是否冲突。
            model_error: 模型调用是否发生错误。
            action_agrees: 行动声明是否与独立机器判断一致。

        Returns:
            融合后的最终状态、原因和裁决详情。
        """
        if not deterministic_passed:
            return VerdictOutcome(
                status="failed",
                failure_code="DETERMINISTIC_CHECK_FAILED",
                reason="确定性校验未通过",
                semantic=semantic,
                visual=visual,
            )
        if model_error or semantic is None:
            return VerdictOutcome(
                status="review",
                failure_code="MODEL_ERROR" if model_error else "INSUFFICIENT_EVIDENCE",
                reason="机器判断时模型调用失败" if model_error else "机器没有生成最终判断",
                semantic=semantic,
                visual=visual,
            )
        if not evidence_valid:
            return VerdictOutcome(
                status="review",
                failure_code="INSUFFICIENT_EVIDENCE",
                reason="引用证据无法在原始观察中核验",
                semantic=semantic,
                visual=visual,
            )
        threshold = self.agreed_confidence_threshold if action_agrees else self.confidence_threshold
        if semantic.confidence < threshold:
            return VerdictOutcome(
                status="review",
                failure_code="INSUFFICIENT_EVIDENCE",
                reason=f"机器判断置信度 {semantic.confidence:.2f} 低于自动结案要求 {threshold:.2f}",
                semantic=semantic,
                visual=visual,
            )
        if plan_conflict:
            return VerdictOutcome(
                status="review",
                failure_code="INSUFFICIENT_EVIDENCE",
                reason="机器判断与执行记录不一致，需要人工确认",
                semantic=semantic,
                visual=visual,
            )
        # 视觉判断只在能力已启用且本轮实际参与裁决时增加约束。
        # 未配置视觉模型本身不是复核理由，DOM 证据仍可独立形成结果。
        if spatial_required and visual_available:
            if visual is None or visual.confidence < self.confidence_threshold:
                return VerdictOutcome(
                    status="review",
                    failure_code="INSUFFICIENT_EVIDENCE",
                    reason="缺少可信的视觉检查结果",
                    semantic=semantic,
                    visual=visual,
                )
            if visual.verdict != semantic.verdict:
                return VerdictOutcome(
                    status="review",
                    failure_code="INSUFFICIENT_EVIDENCE",
                    reason=f"页面信息判断 {semantic.verdict} 与视觉检查 {visual.verdict} 不一致",
                    semantic=semantic,
                    visual=visual,
                )
        status = "passed" if semantic.verdict == "PASS" else "failed"
        return VerdictOutcome(
            status=status,
            failure_code=None if status == "passed" else "GOAL_NOT_MET",
            reason=semantic.reason,
            semantic=semantic,
            visual=visual,
        )
