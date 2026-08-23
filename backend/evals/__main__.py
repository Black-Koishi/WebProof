"""评测命令行入口：python -m backend.evals --suite mixed --repeat 2。"""
import argparse
import json
from pathlib import Path

from backend.evals.runner import ProductSuiteRunner, ensure_business_suite, load_miniwob_suite
from backend.persistence.sqlite import database


def main() -> None:
    """解析 CLI 参数、运行混合评测并保存 JSON 报告。

    Returns:
        无返回值。
    """
    parser = argparse.ArgumentParser(description="运行 Agent 混合评测集")
    parser.add_argument("--suite", choices=("miniwob", "business", "mixed"), default="mixed")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=21600, help="每轮评测总超时（秒）")
    parser.add_argument("--demo-base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--allow-partial-miniwob", action="store_true")
    parser.add_argument("--output", default="artifacts/evals/latest.json")
    args = parser.parse_args()
    database.initialize()
    cases = []
    if args.suite in ("miniwob", "mixed"):
        miniwob = load_miniwob_suite()
        if len(miniwob) != 130 and not args.allow_partial_miniwob:
            raise SystemExit(f"需要 130 个 MiniWoB 用例，当前发现 {len(miniwob)} 个")
        cases.extend(miniwob)
    if args.suite in ("business", "mixed"):
        cases.extend(ensure_business_suite(args.demo_base_url))
    report = ProductSuiteRunner(concurrency=args.concurrency, timeout=args.timeout).run(cases, repetitions=args.repeat)
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(path),
        "total": report.total,
        "oracle_passed": report.oracle_passed,
        "success_rate": report.success_rate,
        "wrong_pass_rate": report.wrong_pass_rate,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
