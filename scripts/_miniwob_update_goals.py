# -*- coding: utf-8 -*-
"""批量更新 MiniWoB 测试用例的 goal 为动态模板：跟随页面顶部指令、以结算信号结束。
只改 DB 数据，不改任何产品代码。"""
import sqlite3

GOAL = (
    "完成页面上的任务：页面顶部会显示任务指令（英文句子，如 "
    "\"Click on the 'submit' button.\"），请阅读指令并按它完成相应操作。"
    "硬性约定（以页面结算区 Last reward 为准，一旦出现就立即结束，不要再继续操作）："
    "若 Last reward 显示大于 0 的正数（如 0.98、1.00），说明任务已成功通过，"
    "立即 finish 并给 verdict=PASS；"
    "若 Last reward 显示 -1（负分，如 -1.00），说明任务已判负、本轮未通过，"
    "立即 finish 并给 verdict=FAIL。"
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
