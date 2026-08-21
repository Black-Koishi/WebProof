"""Independent semantic/visual judgment fusion for final run outcomes."""
from typing import Literal, Optional

from pydantic import BaseModel, Field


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
    reason: str
    fact_ids: list[str] = Field(default_factory=list)


class VisualJudgment(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    confidence: float = Field(ge=0, le=1)
    reason: str
    evidence: list[str] = Field(default_factory=list)


class VerdictOutcome(BaseModel):
    status: Literal["passed", "failed", "review"]
    failure_code: Optional[FailureCode] = None
    reason: str
    semantic: Optional[SemanticJudgment] = None
    visual: Optional[VisualJudgment] = None


class VerdictEngine:
    """Implement the complete, deterministic fusion table in one public seam."""

    def __init__(self, confidence_threshold: float = 0.75,
                 agreed_confidence_threshold: float = 0.6):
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
        if spatial_required:
            if not visual_available:
                return VerdictOutcome(
                    status="review",
                    failure_code="VISUAL_CAPABILITY_REQUIRED",
                    reason="该任务需要视觉能力，但视觉模型未配置",
                    semantic=semantic,
                )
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
