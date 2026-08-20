# -*- coding: utf-8 -*-
"""批量更新 MiniWoB 测试用例的 goal 为动态模板：跟随页面顶部指令、以结算信号结束。
只改 DB 数据，不改任何产品代码。"""
import sqlite3

GOAL = (
    "完成页面上的任务：页面顶部会显示任务指令（英文句子，如 "
    "\"Click on the 'submit' button.\"），请阅读指令并按它完成相应操作；"
    "任务完成后页面会显示结算结果（Last reward），确认后结束。"
    "硬性约定：页面结算区若显示 Last reward 为 -1（负分，如 -1.00），"
    "表示任务已被判负、本轮未通过——必须立即 finish 并给 verdict=FAIL，"
    "不要再继续任何操作。"
)

conn = sqlite3.connect("web_test_agent.db")
cur = conn.cursor()
cur.execute(
    """
    UPDATE test_cases SET goal = ? WHERE id IN (
      SELECT tc.id FROM test_cases tc JOIN projects p ON p.id = tc.project_id
      WHERE p.name LIKE '%MiniWoB%'
    )
    """,
    (GOAL,),
)
print("updated goals:", cur.rowcount)
conn.commit()
conn.close()
