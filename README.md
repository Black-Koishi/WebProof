# Web Test Agent

基于 LangGraph + Playwright 的自主 Web 测试 Agent：将网页转换为结构化页面快照，由 LLM 根据测试目标动态选择浏览器 Action，失败后重新观察与规划，最终由确定性断言判定 PASS/FAIL。

> 完整设计与契约见 `docs/project2-final.md`（内部文档，不提交）。

## 快速开始（D1）

```bash
# 1. 安装依赖
pip install -r requirements.txt
playwright install chromium

# 2. 启动被测 demo 站点（另开一个终端）
uvicorn demo_site.server:app --port 8000

# 3. 跑 D1 验收：observe → 决策 → 执行 → 重观察 闭环
python scripts/d1_verify.py            # 规则 stub 决策
python scripts/d1_verify.py --llm      # DeepSeek 决策（先复制 .env.example 为 .env 并填 key）

# 4. 跑 D2 验收：QA Runtime 循环（LLM 决策优先，失败回退规则 stub）
python scripts/d2_verify.py            # 无 .env 时自动回退规则 stub，闭环仍可跑通
python scripts/d2_verify.py --no-llm   # 强制规则 stub（不依赖网络）

# 5. 跑 D3 验收：失败恢复 + test_case 配置化（start_url/goal/assertions 从 JSON 读取）
python scripts/d3_verify.py            # 登录 golden path（test_cases/login.json）
python scripts/d3_verify.py --fault    # 故障注入：首次决策故意选不存在的元素，
                                       #   验证「执行失败 → 重新观察 → re-plan」恢复
```

> v2.0：不使用现成 Browser Agent（Browser Use）；Agent 编排基于 **LangGraph 循环图**（Observe→Decide→Act→Evaluate），BrowserAdapter 为确定性执行层（Playwright），QA 领域层（Observation / Action Schema / 断言 / 恢复语义）全部自研。

## 目录结构

```
backend/
  contracts.py          # PageSnapshot / Action / Assertion 契约
  llm.py                # LLM 决策层（OpenAI 兼容，可切 provider）
  browser_adapter.py    # 浏览器接口（observe/click/input/断言），Playwright 实现
  runtime.py            # QA Runtime：Agent 主循环（观察→决策→执行→记录 + 护栏 + finish gate）
demo_site/              # 被测对象：静态多页 demo 站（login/products/cart/checkout/success + /reset）
test_cases/             # Test Case 配置（JSON，D4 起改为 SQLite 存储）
scripts/
  d1_verify.py          # D1 闭环验收脚本（observe→决策→执行→重观察）
  d2_verify.py          # D2 验收脚本（QA Runtime 跑登录 golden path：LLM 决策 + finish gate 断言）
  d3_verify.py          # D3 验收脚本（失败恢复 + 从 test_case 读取配置，--fault 故障注入演示）
```
