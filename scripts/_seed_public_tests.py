"""在目标环境创建公开网站测试项目（最终方案：5正5反）并可选启动运行。

用法：
  python -m scripts._seed_public_tests --seed-only   # 只建数据不运行
  python -m scripts._seed_public_tests               # 建数据并启动运行
幂等：同名项目/用例已存在则复用。
"""
import json
import sys

from backend.services.run_service import (
    create_project, create_test_case, create_run_task, get_project_overview, list_projects,
)

# (项目名, base_url, 用例列表[(名称, start_url, goal, 断言, timeout)])
PLAN = [
    ("百度百科", "https://baike.baidu.com", [
        ("搜索人工智能词条", "https://baike.baidu.com/",
         "在百度百科首页的搜索框中输入“人工智能”并搜索，确认能进入“人工智能”的词条页面。", None, 240),
        ("相关词条跳转", "https://baike.baidu.com/item/人工智能",
         "在百度百科的“人工智能”词条页面中，向下滚动页面找到“相关词条”卡片区域，点击其中的任意一个词条（例如“机器人”），确认能跳转到对应的新词条页面。", None, 300),
        ("寻找不存在的用户论坛", "https://baike.baidu.com/",
         "测试百度百科是否提供“用户论坛”功能：若网站提供用户论坛入口且可以访问，测试通过；若网站未提供该功能，测试失败。", None, 240),
        ("词条导出PDF功能", "https://baike.baidu.com/item/人工智能",
         "测试百度百科词条页是否提供“导出为PDF”或“打印”功能：若网站提供导出或打印功能，测试通过；若网站未提供该功能，测试失败。", None, 240),
    ]),
    ("必应中国", "https://cn.bing.com", [
        ("搜索 LangGraph", "https://cn.bing.com/",
         "在必应搜索框中输入“LangGraph”并搜索，确认能进入搜索结果页并看到相关结果标题。",
         [{"kind": "url_contains", "target": "search?q="}], 240),
        ("搜索结果视频下载功能", "https://cn.bing.com/",
         "测试必应搜索结果是否提供视频下载功能：若网页提供视频下载入口且能下载，测试通过；若网页未提供任何下载功能，测试失败。", None, 240),
    ]),
    ("B站", "https://www.bilibili.com", [
        ("排行榜加载", "https://www.bilibili.com/v/popular/rank/",
         "打开B站排行榜页面，确认榜单内容正常加载，能看到视频排行列表。", None, 240),
        ("排行榜分类切换", "https://www.bilibili.com/v/popular/rank/",
         "在B站排行榜页面，点击顶部的分类标签（如“电影”或“国创”），确认榜单内容切换到对应分类。", None, 240),
        ("网页版视频下载功能", "https://www.bilibili.com/video/BV1GJ411x7h7",
         "测试B站网页版是否提供“下载视频”功能：若网页提供下载入口且能下载当前视频，测试通过；若网页未提供该功能，测试失败。", None, 240),
    ]),
    ("豆瓣", "https://movie.douban.com", [
        ("电影在线播放功能", "https://movie.douban.com/subject/1292052/",
         "测试豆瓣电影详情页是否提供在线播放功能：若网站提供在线播放入口且能观看完整影片，测试通过；若网站未提供该功能，测试失败。", None, 240),
    ]),
]

REPORT = {"projects": [], "cases": []}


def get_or_create_project(name, base_url):
    for p in list_projects():
        if p["name"] == name:
            return p
    return create_project(name, base_url=base_url, description="公开网站功能抽查")


def get_or_create_case(project_id, name, start_url, goal, assertions, timeout):
    overview = get_project_overview(project_id)
    for tc in (overview or {}).get("test_cases", []):
        if tc["name"] == name:
            return tc
    return create_test_case(project_id, name, start_url, goal, assertions=assertions,
                            max_steps=25, timeout=timeout)


def main():
    seed_only = "--seed-only" in sys.argv
    for project_name, base_url, cases in PLAN:
        project = get_or_create_project(project_name, base_url)
        REPORT["projects"].append({"name": project_name, "id": project["id"]})
        for (case_name, start_url, goal, assertions, timeout) in cases:
            tc = get_or_create_case(project["id"], case_name, start_url, goal, assertions, timeout)
            REPORT["cases"].append({"project": project_name, "case": case_name, "id": tc["id"]})
            print(f"[seeded] {project_name} / {case_name} -> case#{tc['id']}", flush=True)
            if seed_only:
                continue
            task = create_run_task(project["id"], case_name, [{"test_case_id": tc["id"]}],
                                   concurrency=1)
            print(f"[started] {project_name} / {case_name} -> run#{task['primary_run_id']}", flush=True)
    with open("artifacts/public_tests_report.json", "w", encoding="utf-8") as fh:
        json.dump(REPORT, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
