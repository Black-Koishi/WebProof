"""在本地创建三个公开网站测试项目并逐个运行，收集结果用于调优。"""
import json
import sys
import time

from backend.services.run_service import (
    create_project, create_test_case, create_run_task, get_run, list_projects,
)

# (项目名, base_url, 用例列表[(名称, start_url, goal, 断言或None)])
PLAN = [
    ("百度百科", "https://baike.baidu.com", [
        ("搜索人工智能词条", "https://baike.baidu.com/",
         "在百度百科首页的搜索框中输入“人工智能”并搜索，确认能进入“人工智能”的词条页面。", None),
        ("相关词条跳转", "https://baike.baidu.com/item/人工智能",
         "在百度百科的“人工智能”词条页面中，向下滚动页面找到“相关词条”卡片区域，点击其中的任意一个词条（例如“机器人”），确认能跳转到对应的新词条页面。", None),
        ("寻找不存在的用户论坛", "https://baike.baidu.com/",
         "在百度百科网站上寻找“用户论坛”入口，尝试进入它。", None),
    ]),
    ("必应中国", "https://cn.bing.com", [
        ("搜索 LangGraph", "https://cn.bing.com/",
         "在必应搜索框中输入“LangGraph”并搜索，确认能进入搜索结果页并看到相关结果标题。",
         [{"kind": "url_contains", "target": "search?q="}]),
        ("搜索后断言必败路径", "https://cn.bing.com/",
         "在必应搜索框中输入“人工智能”并搜索，确认能进入搜索结果页。",
         [{"kind": "url_contains", "target": "/search-result"}]),
    ]),
    ("B站", "https://www.bilibili.com", [
        ("排行榜加载", "https://www.bilibili.com/v/popular/rank/",
         "打开B站排行榜页面，确认榜单内容正常加载，能看到视频排行列表。", None),
        ("搜索AI编程", "https://www.bilibili.com/",
         "在B站首页搜索“AI编程”，确认能进入搜索结果页面并看到相关视频。", None),
    ]),
]

REPORT = {"projects": [], "cases": [], "runs": []}


def get_or_create_project(name, base_url):
    for p in list_projects():
        if p["name"] == name:
            return p
    return create_project(name, base_url=base_url, description="公开网站功能抽查")


def get_or_create_case(project_id, name, start_url, goal, assertions):
    from backend.services.run_service import get_project_overview
    overview = get_project_overview(project_id)
    for tc in (overview or {}).get("test_cases", []):
        if tc["name"] == name:
            return tc
    timeout = 300 if name == "相关词条跳转" else 240
    return create_test_case(project_id, name, start_url, goal, assertions=assertions,
                            max_steps=25, timeout=timeout)


def main():
    seed_only = "--seed-only" in sys.argv
    for project_name, base_url, cases in PLAN:
        project = get_or_create_project(project_name, base_url)
        REPORT["projects"].append({"name": project_name, "id": project["id"]})
        for (case_name, start_url, goal, assertions) in cases:
            tc = get_or_create_case(project["id"], case_name, start_url, goal, assertions)
            REPORT["cases"].append({"project": project_name, "case": case_name, "id": tc["id"]})
            print(f"[seeded] {project_name} / {case_name} -> case#{tc['id']}", flush=True)
            if seed_only:
                continue
            task = create_run_task(project["id"], case_name, [{"test_case_id": tc["id"]}],
                                   concurrency=1)
            run_id = task["primary_run_id"]
            REPORT["runs"].append({
                "project": project_name, "case": case_name,
                "run_id": run_id, "started": True,
            })
            print(f"[started] {project_name} / {case_name} -> run#{run_id}", flush=True)
    with open("artifacts/public_tests_report.json", "w", encoding="utf-8") as fh:
        json.dump(REPORT, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
