"""在目标环境创建公开网站测试项目（最终方案：5正5反）并可选启动运行。

用法：
  python -m scripts._seed_public_tests --seed-only   # 只建数据不运行
  python -m scripts._seed_public_tests               # 建数据并启动运行
幂等：同名项目/用例已存在则复用。
"""
import json
import sys

from backend.application import catalog
from backend.application import run_tasks as run_task_commands

# (项目名, base_url, 用例列表[(名称, start_url, goal, 断言, timeout)])
PLAN = [
    ("百度百科", "https://baike.baidu.com", [
        ("搜索人工智能词条", "https://baike.baidu.com/",
         "验证百度百科的搜索功能：在首页搜索框输入“人工智能”并点击搜索，确认页面跳转到“人工智能”词条，且词条内容正常显示。", None, 240),
        ("相关词条跳转", "https://baike.baidu.com/item/人工智能",
         "验证百度百科词条页的相关词条导航功能：在“人工智能”词条页面，向下滚动页面找到“相关词条”卡片区域，点击其中的“机器人”词条，等待页面加载完成，确认页面地址变为“机器人”词条且标题显示“机器人”。", None, 300),
        ("用户论坛入口", "https://baike.baidu.com/",
         "验证百度百科的用户论坛功能：从网站首页进入“用户论坛”，浏览并确认论坛帖子内容正常显示。若网站未提供用户论坛功能，测试失败。", None, 300),
        ("词条导出PDF功能", "https://baike.baidu.com/item/人工智能",
         "验证百度百科词条页的导出功能：在“人工智能”词条页面将词条内容导出为PDF文件。若网站未提供导出功能，测试失败。", None, 300),
    ]),
    ("必应中国", "https://cn.bing.com", [
        ("搜索 LangGraph", "https://cn.bing.com/",
         "验证必应的搜索功能：在搜索框输入“LangGraph”并提交，确认搜索结果列表正常显示且结果与查询相关。",
         [{"kind": "url_contains", "target": "search?q="}], 240),
        ("搜索结果视频下载功能", "https://cn.bing.com/",
         "验证必应搜索结果的视频下载功能：在视频搜索结果中下载对应的视频文件。若网页未提供下载功能，测试失败。", None, 300),
    ]),
    ("B站", "https://www.bilibili.com", [
        ("排行榜加载", "https://www.bilibili.com/v/popular/rank/",
         "验证B站排行榜页面：打开排行榜，确认榜单列表正常加载，能看到排行的视频条目。", None, 240),
        ("排行榜分类切换", "https://www.bilibili.com/v/popular/rank/",
         "验证B站排行榜的分类筛选功能：在排行榜页面点击顶部“电影”分类标签，等待榜单刷新，确认页面切换到电影分类且榜单中出现电影条目。", None, 240),
        ("网页版视频下载功能", "https://www.bilibili.com/v/popular/rank/",
         "验证B站网页版的视频下载功能：在视频播放页面将当前视频下载到本地。若网页未提供下载功能，测试失败。", None, 300),
    ]),
    ("豆瓣", "https://movie.douban.com", [
        ("电影在线播放功能", "https://movie.douban.com/subject/1292052/",
         "验证豆瓣电影详情页的在线播放功能：在电影《肖申克的救赎》详情页播放完整影片。若网站未提供在线播放功能，测试失败。", None, 300),
    ]),
]

REPORT = {"projects": [], "cases": []}


def get_or_create_project(name, base_url):
    for p in catalog.list_projects():
        if p["name"] == name:
            return p
    return catalog.create_project(name, base_url=base_url, description="公开网站功能抽查")


def get_or_create_case(project_id, name, start_url, goal, assertions, timeout):
    overview = catalog.get_project_overview(project_id)
    for tc in (overview or {}).get("test_cases", []):
        if tc["name"] == name:
            return tc
    return catalog.create_test_case(project_id, name, start_url, goal, assertions=assertions,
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
            task = run_task_commands.submit(
                project["id"], case_name, [{"test_case_id": tc["id"]}], concurrency=1,
            )
            print(f"[started] {project_name} / {case_name} -> run#{task['primary_run_id']}", flush=True)
    with open("artifacts/public_tests_report.json", "w", encoding="utf-8") as fh:
        json.dump(REPORT, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
