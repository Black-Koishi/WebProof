"""Product-backed suite runner and reproducibility metadata."""
from __future__ import annotations

import hashlib
import subprocess
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from backend.application import catalog
from backend.application import run_tasks as run_task_commands
from backend.evals.module import EvaluationCase, EvaluationModule, EvaluationRecord, load_business_suite
from backend.evals.acceptance import assess, capture_current_baseline
from backend.persistence.sqlite import run_queries
from backend.reasoning.prompts import SEMANTIC_JUDGE_PROMPT, SYSTEM_PROMPT, VISUAL_DECISION_PROMPT, VISION_PROMPT
from backend.services import settings_service


TERMINAL = {"passed", "failed", "review", "error", "cancelled"}

# ── 评测集与可复现信息 ──────────────────────────────

def evaluation_metadata() -> dict:
    """记录模型摘要、提示词版本和代码版本，不记录密钥。

    Returns:
        处理得到的结构化数据。
    """
    prompt_blob = "\n".join((SYSTEM_PROMPT, VISUAL_DECISION_PROMPT, SEMANTIC_JUDGE_PROMPT, VISION_PROMPT))
    try:
        code_version = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip() or "working-tree"
    except Exception:
        code_version = "working-tree"
    settings = settings_service.list_public_settings()
    for value in settings.values():
        value.pop("api_key_hint", None)
        value.pop("last_error", None)
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "models": settings,
        "prompt_version": hashlib.sha256(prompt_blob.encode()).hexdigest()[:16],
        "code_version": code_version,
    }


def load_miniwob_suite() -> list[EvaluationCase]:
    """从产品测试定义中发现并装配 MiniWoB 评测集。

    Returns:
        可直接运行的评测用例列表。
    """
    cases = []
    for item in catalog.list_test_cases(scope="active"):
        haystack = f"{item.get('project_name', '')} {item.get('base_url', '')}".casefold()
        if "miniwob" not in haystack:
            continue
        detail = catalog.get_test_case(item["id"])
        cases.append(EvaluationCase(
            id=f"miniwob-{detail['id']}",
            suite="miniwob",
            name=detail["name"],
            category="MiniWoB",
            start_url=detail["start_url"],
            goal=detail["goal"],
            assertions=detail.get("assertions") or [],
            test_case_id=detail["id"],
        ))
    return cases


def ensure_business_suite(base_url: str) -> list[EvaluationCase]:
    """把本地业务流程同步为可通过真实产品调度运行的测试用例。

    Args:
        base_url: 项目对应的网站基础地址。

    Returns:
        可直接运行的评测用例列表。
    """
    project_name = "Agent Eval · Local"
    project = next(
        (item for item in catalog.list_projects(scope="all") if item["name"] == project_name),
        None,
    )
    if project is None:
        project = catalog.create_project(project_name, base_url, "12 个本地确定性评测流程")
    elif project.get("archived_at"):
        project = catalog.restore_project(project["id"])
        project = catalog.update_project(project["id"], project_name, base_url, project.get("description", ""))
    elif project.get("base_url") != base_url:
        project = catalog.update_project(project["id"], project_name, base_url, project.get("description", ""))
    existing = {
        item["name"]: item for item in catalog.list_test_cases(project["id"], scope="active")
    }
    prepared = []
    for case in load_business_suite():
        name = f"[EVAL] {case.name}"
        current = existing.get(name)
        if current is None:
            current = catalog.create_test_case(
                project["id"], name, case.start_url, case.goal, case.assertions, 25, 120
            )
        elif any((
            current["start_url"] != case.start_url,
            current["goal"] != case.goal,
            current.get("assertions") != case.assertions,
        )):
            current = catalog.update_test_case(
                current["id"], name, case.start_url, case.goal, case.assertions, 25, 120
            )
        prepared.append(case.model_copy(update={"test_case_id": current["id"]}))
    return prepared


def _oracle(case: EvaluationCase, run: dict) -> tuple[bool, bool | None]:
    """使用环境奖励或确定性校验给出独立成功信号。

    Args:
        case: 当前评测用例。
        run: 当前运行记录或运行函数。

    Returns:
        按函数约定排列的结果元组。
    """
    if case.suite == "miniwob":
        oracle = run.get("oracle") or {}
        if not oracle.get("available"):
            return False, None
        reward = oracle.get("reward")
        passed = bool(reward > 0) if isinstance(reward, (int, float)) else bool(oracle.get("done"))
        return True, passed
    checks = (run.get("assertions") or {}).get("deterministic") or []
    if not checks:
        return False, None
    return True, all(item.get("ok") is True for item in checks)


class ProductSuiteRunner:
    """Run cases through the real task scheduler, then score them with external Oracles."""

    def __init__(self, *, concurrency: int = 3, poll_interval: float = 1.0, timeout: float = 21600):
        """配置真实调度器的并发、轮询间隔和整轮超时。

        Args:
            concurrency: 运行任务允许的并行执行数。
            poll_interval: 轮询运行结果的时间间隔，单位为秒。
            timeout: 允许执行的最长时间，单位为秒。
        """
        self.concurrency = max(1, concurrency)
        self.poll_interval = poll_interval
        self.timeout = timeout

    def run(self, cases: list[EvaluationCase], *, repetitions: int = 1):
        """运行指定轮数并附加基线验收结果。

        Args:
            cases: 待评测或待执行的测试用例集合。
            repetitions: 评测集重复运行次数。

        Returns:
            包含本轮记录和基线验收结果的评测报告。
        """
        baseline = capture_current_baseline(cases)
        records: list[EvaluationRecord] = []
        for repetition in range(1, repetitions + 1):
            records.extend(self._run_repetition(cases, repetition))
        report = EvaluationModule().build_report(records, metadata=evaluation_metadata())
        report.acceptance = assess(report, baseline)
        return report

    def _run_repetition(self, cases: list[EvaluationCase], repetition: int) -> list[EvaluationRecord]:
        """按项目创建真实运行任务，等待终态后用 Oracle 评分。

        Args:
            cases: 待评测或待执行的测试用例集合。
            repetition: 当前重复运行序号。

        Returns:
            本轮产生的评测记录列表。
        """
        grouped = defaultdict(list)
        for case in cases:
            if case.test_case_id is None:
                raise ValueError(f"评测用例 {case.id} 尚未绑定产品测试用例")
            detail = catalog.get_test_case(case.test_case_id)
            grouped[detail["project_id"]].append(case)
        bindings = []
        for project_id, group in grouped.items():
            task = run_task_commands.submit(
                project_id,
                f"Agent Eval · 第 {repetition} 轮",
                [{"test_case_id": case.test_case_id} for case in group],
                concurrency=min(self.concurrency, len(group)),
                description="由统一评测模块创建",
            )
            bindings.extend(zip(group, task["run_ids"]))
        deadline = time.monotonic() + self.timeout
        pending = {run_id for _, run_id in bindings}
        while pending and time.monotonic() < deadline:
            pending = {
                run_id for run_id in pending
                if (run_queries.get_run(run_id) or {}).get("status") not in TERMINAL
            }
            if pending:
                time.sleep(self.poll_interval)
        if pending:
            raise TimeoutError(f"评测超时，仍有 {len(pending)} 个运行未完成")
        records = []
        for case, run_id in bindings:
            run = run_queries.get_run(run_id)
            oracle_available, oracle_passed = _oracle(case, run)
            records.append(EvaluationRecord(
                case_id=case.id,
                case_name=case.name,
                category=case.category,
                suite=case.suite,
                repetition=repetition,
                oracle_available=oracle_available,
                oracle_passed=oracle_passed,
                agent_status=run["status"],
                failure_code=run.get("failure_code") or "",
                fail_reason=run.get("fail_reason") or "",
                metrics=run.get("metrics") or {},
                duration=float(run.get("duration") or 0),
                run_id=run_id,
            ))
        return records
