"""MiniWoB 批量创建 Test Case：所有官方任务统一用动态 goal（跟随页面顶部指令）。"""
import argparse
import json
import re
import urllib.request
from pathlib import Path

API = "http://localhost:8010"

# 注意：MiniWoB 任务每次加载随机生成，静态 query 抄写会与实际目标不符，
# 因此统一用动态 goal——agent 以页面顶部 #query 指令为准，以 reward 结算为完成信号。
DYNAMIC_GOAL = (
    "完成页面上的任务：页面顶部会显示任务指令（英文句子，如 "
    "\"Click on the 'submit' button.\"），请阅读指令并按它完成相应操作。"
    "硬性规定：若页面结算区 Last reward 显示大于 0 的正数（如 0.98、1.00），"
    "说明任务已成功通过，立即 finish 并给 verdict=PASS；"
    "若 Last reward 显示 -1（负分，如 -1.00），说明任务已判负、本轮未通过，"
    "立即 finish 并给 verdict=FAIL。"
)


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def extract_query(content: str):
    m = re.search(r'id="query"[^>]*>(.*?)</div>', content, re.S)
    if not m:
        return None
    text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
    return text or None


def parse_args():
    """解析 MiniWoB HTML 目录等命令行参数。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "html_dir",
        type=Path,
        help="MiniWoB++ 的 miniwob/html/miniwob 目录",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    html_dir = args.html_dir.expanduser().resolve()
    if not html_dir.is_dir():
        raise FileNotFoundError(f"MiniWoB HTML 目录不存在：{html_dir}")

    # MiniWoB 项目
    projects = call("GET", "/projects")
    proj = next((p for p in projects if p["name"] == "MiniWoB++"), None)
    if proj is None:
        raise RuntimeError("MiniWoB++ 项目不存在")
    pid = proj["id"]

    existing = {tc["start_url"] for tc in call("GET", "/test-cases")}

    files = sorted(html_dir.glob("*.html"))
    created = 0
    skipped = 0
    for f in files:
        start_url = f"/miniwob/{f.name}"
        if start_url in existing:
            skipped += 1
            continue
        content = f.read_text(encoding="utf-8", errors="replace")
        _ = content  # 不再解析静态 query：统一使用动态 goal
        goal = DYNAMIC_GOAL
        call("POST", "/test-cases", {
            "project_id": pid,
            "name": f"{f.stem}",
            "start_url": start_url,
            "goal": goal,
            "assertions": [],
            "timeout": 600,  # 多步任务（book-flight 等）300s 仍不够：给足 10 分钟
        })
        created += 1
    print(f"创建 {created} 个，跳过已存在 {skipped} 个（共 {len(files)} 个任务）")


if __name__ == "__main__":
    main()
