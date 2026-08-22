"""Acceptance thresholds for the effect-first Agent milestone."""
from __future__ import annotations

from pydantic import BaseModel, Field

from backend.evals.module import EvaluationCase, EvaluationReport
from backend.persistence.sqlite import run_queries


SPATIAL_BASELINE_TASKS = {
    "click-color", "click-shades", "click-shape", "drag-cube", "drag-items-grid",
    "drag-items", "drag-shapes-2", "drag-shapes", "drag-sort-numbers", "draw-line",
    "find-midpoint", "grid-coordinate", "highlight-text-2", "highlight-text",
    "hover-shape", "moving-items", "simon-says", "use-slider-2", "visual-addition",
}
DOM_CONTROL_CATEGORIES = {"登录", "表单", "购物车", "编辑删除", "弹窗", "动态内容", "多标签页", "文件上传"}


class EvaluationBaseline(BaseModel):
    """与新评测结果比较所需的最小历史基线。"""
    passed_case_names: set[str] = Field(default_factory=set)
    average_llm_calls: float = 0
    average_duration: float = 0


def capture_current_baseline(cases: list[EvaluationCase]) -> EvaluationBaseline:
    """从每个 MiniWoB 用例的最近执行捕获回退与成本基线。

    Args:
        cases: 待评测或待执行的测试用例集合。

    Returns:
        从当前评测报告提取的基线指标。
    """
    latest = []
    passed = set()
    for case in cases:
        if case.suite != "miniwob" or case.test_case_id is None:
            continue
        runs = run_queries.list_runs(test_case_id=case.test_case_id)
        if not runs:
            continue
        run = runs[0]
        latest.append(run)
        if run.get("status") == "passed":
            passed.add(case.name)
    return EvaluationBaseline(
        passed_case_names=passed,
        average_llm_calls=(
            sum(float((item.get("metrics") or {}).get("llm_calls", 0) or 0) for item in latest) / len(latest)
            if latest else 0
        ),
        average_duration=(
            sum(float(item.get("duration") or 0) for item in latest) / len(latest)
            if latest else 0
        ),
    )


def assess(report: EvaluationReport, baseline: EvaluationBaseline) -> dict:
    """按效果优先计划中的门槛生成完整验收表。

    Args:
        report: 当前评测报告。
        baseline: 用于比较的评测基线。

    Returns:
        处理得到的结构化数据。
    """
    mini = [item for item in report.records if item.suite == "miniwob"]
    business = [item for item in report.records if item.suite == "business"]
    repetitions = max((item.repetition for item in report.records), default=1)
    mini_pass_average = sum(item.oracle_passed is True for item in mini) / repetitions
    spatial_pass_average = sum(
        item.oracle_passed is True and item.case_name in SPATIAL_BASELINE_TASKS for item in mini
    ) / repetitions
    baseline_regressions = {
        item.case_name for item in mini
        if item.case_name in baseline.passed_case_names and item.oracle_passed is False
    }
    business_all_pass = bool(business) and all(item.oracle_passed is True for item in business)
    dom_only_clean = all(
        int((item.metrics or {}).get("visual_calls", 0) or 0) == 0
        for item in business if item.category in DOM_CONTROL_CATEGORIES
    )
    call_limit = baseline.average_llm_calls * 1.3 if baseline.average_llm_calls else None
    duration_limit = baseline.average_duration * 1.35 if baseline.average_duration else None
    mini_average_calls = (
        sum(float((item.metrics or {}).get("llm_calls", 0) or 0) for item in mini) / len(mini)
        if mini else 0
    )
    mini_average_duration = (
        sum(float(item.duration or 0) for item in mini) / len(mini) if mini else 0
    )
    checks = {
        "miniwob_average_at_least_105": mini_pass_average >= 105,
        "spatial_at_least_12": spatial_pass_average >= 12,
        "business_all_pass": business_all_pass,
        "baseline_regressions_at_most_3": len(baseline_regressions) <= 3,
        "wrong_pass_rate_at_most_3_percent": report.wrong_pass_rate <= 0.03,
        "model_calls_at_most_1_3x": call_limit is None or mini_average_calls <= call_limit,
        "duration_at_most_1_35x": duration_limit is None or mini_average_duration <= duration_limit,
        "dom_controls_used_no_vision": dom_only_clean,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "values": {
            "miniwob_pass_average": mini_pass_average,
            "spatial_pass_average": spatial_pass_average,
            "business_passed": sum(item.oracle_passed is True for item in business),
            "baseline_regressions": sorted(baseline_regressions),
            "average_llm_calls": mini_average_calls,
            "average_duration": mini_average_duration,
        },
        "limits": {"average_llm_calls": call_limit, "average_duration": duration_limit},
    }
