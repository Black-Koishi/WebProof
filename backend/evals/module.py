"""Unified mixed-suite evaluation records and reports."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field


SUITE_DIR = Path(__file__).resolve().parent / "suites"


class EvaluationCase(BaseModel):
    id: str
    suite: str
    name: str
    category: str
    start_url: str
    goal: str
    assertions: list[dict] = Field(default_factory=list)
    test_case_id: Optional[int] = None


class EvaluationRecord(BaseModel):
    case_id: str
    case_name: str = ""
    category: str = ""
    suite: str
    repetition: int = 1
    oracle_available: bool = True
    oracle_passed: Optional[bool] = None
    agent_status: str
    failure_code: str = ""
    fail_reason: str = ""
    metrics: dict = Field(default_factory=dict)
    duration: float = 0
    run_id: Optional[int] = None


class EvaluationReport(BaseModel):
    total: int
    oracle_available: int
    oracle_passed: int
    success_rate: float
    wrong_pass_rate: float
    failure_categories: dict[str, int]
    averages: dict[str, float]
    suites: dict[str, dict]
    metadata: dict
    records: list[EvaluationRecord]
    acceptance: dict = Field(default_factory=dict)


FAILURE_NAMES = {
    "INSUFFICIENT_EVIDENCE": "证据不足",
    "VISUAL_CAPABILITY_REQUIRED": "观察不足",
    "MODEL_ERROR": "模型故障",
    "GUARD_EXHAUSTED": "护栏触顶",
    "ACTION_UNSUPPORTED": "动作不支持",
    "DETERMINISTIC_CHECK_FAILED": "执行失败",
    "GOAL_NOT_MET": "执行失败",
}

# ── 报告规范化 ──────────────────────────────────────

def _sanitize(value):
    """递归删除评测元数据中可能包含密钥的字段。

    Args:
        value: 需要校验、转换或保存的值。

    Returns:
        已递归移除密钥字段的安全副本。
    """
    if isinstance(value, dict):
        return {
            key: _sanitize(item)
            for key, item in value.items()
            if not any(secret in key.casefold() for secret in ("api_key", "secret", "password", "token"))
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def _category(record: EvaluationRecord) -> Optional[str]:
    """结合外部 Oracle 区分执行失败和错误判定。

    Args:
        record: 当前要转换或保存的结构化记录。

    Returns:
        处理结果；没有可用结果时返回 `None`。
    """
    if record.oracle_available and record.oracle_passed is False and record.agent_status == "passed":
        return "错误 PASS"
    if record.oracle_available and record.oracle_passed is True and record.agent_status == "failed":
        return "错误 FAIL"
    if record.oracle_passed is True:
        return None
    return FAILURE_NAMES.get(record.failure_code, "执行失败")


class EvaluationModule:
    """Stable Interface for suite execution results, independent from the executor."""

    def build_report(self, records: list[EvaluationRecord], metadata: Optional[dict] = None) -> EvaluationReport:
        """聚合成功率、错误判定、失败分类与平均成本。

        Args:
            records: 评测过程中产生的记录集合。
            metadata: 不包含密钥的评测环境摘要。

        Returns:
            包含汇总、分类和原始记录的评测报告。
        """
        available = [item for item in records if item.oracle_available and item.oracle_passed is not None]
        successes = sum(item.oracle_passed is True for item in available)
        wrong_passes = sum(
            item.oracle_passed is False and item.agent_status == "passed" for item in available
        )
        categories = Counter(filter(None, (_category(item) for item in records)))
        metric_names = (
            "actions", "llm_calls", "dom_calls", "visual_calls", "input_tokens",
            "output_tokens", "model_latency_ms", "retries",
        )
        averages = {
            name: round(sum(float(item.metrics.get(name, 0) or 0) for item in records) / len(records), 3)
            if records else 0.0
            for name in metric_names
        }
        averages["duration"] = (
            round(sum(float(item.duration or 0) for item in records) / len(records), 3)
            if records else 0.0
        )
        suites = {}
        for suite in sorted({item.suite for item in records}):
            group = [item for item in records if item.suite == suite]
            group_available = [item for item in group if item.oracle_available and item.oracle_passed is not None]
            group_passed = sum(item.oracle_passed is True for item in group_available)
            suites[suite] = {
                "total": len(group),
                "oracle_available": len(group_available),
                "passed": group_passed,
                "success_rate": round(group_passed / len(group_available), 4) if group_available else 0,
            }
        return EvaluationReport(
            total=len(records),
            oracle_available=len(available),
            oracle_passed=successes,
            success_rate=successes / len(available) if available else 0,
            wrong_pass_rate=wrong_passes / len(available) if available else 0,
            failure_categories=dict(categories),
            averages=averages,
            suites=suites,
            metadata=_sanitize(metadata or {}),
            records=records,
        )

    def run(self, cases: list[EvaluationCase], executor, *, repetitions: int = 1, metadata=None):
        """通过可替换执行器运行评测集，并返回统一报告。

        Args:
            cases: 待评测或待执行的测试用例集合。
            executor: 负责执行单个评测用例的函数。
            repetitions: 评测集重复运行次数。
            metadata: 不包含密钥的评测环境摘要。

        Returns:
            包含全部执行记录和汇总指标的评测报告。
        """
        records = []
        for repetition in range(1, repetitions + 1):
            for case in cases:
                raw = executor.run_case(case)
                records.append(EvaluationRecord(
                    case_id=case.id,
                    case_name=case.name,
                    category=case.category,
                    suite=case.suite,
                    repetition=repetition,
                    **raw,
                ))
        return self.build_report(records, metadata=metadata)


def load_business_suite() -> list[EvaluationCase]:
    """从仓库内 JSON 定义加载 12 个本地业务流程。

    Returns:
        可直接运行的评测用例列表。
    """
    raw = json.loads((SUITE_DIR / "business.json").read_text(encoding="utf-8"))
    return [EvaluationCase(**item) for item in raw]
