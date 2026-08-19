# Web Test Agent —— AI 自主 Web 测试平台

**一个会自己操作网页的 AI 测试工程师**：用户只需给出「网站地址 + 测试目标 + 成功条件」，AI 自主观察网页并通过浏览器执行点击、输入、导航等操作，遇到失败后根据最新页面状态重新决策，最终由确定性断言判定 PASS/FAIL，保存完整执行轨迹、截图与失败现场。

> 完整产品定义见 `docs/PRD.md`（定位 / 四对象 / 页面结构 / 边界）。
> 设计与契约见 `docs/project2-final.md`（内部文档，不提交）。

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

# 6. 跑 D4 验收：后端四对象 API + SQLite + 后台 run（另开一个终端）
uvicorn backend.api:app --port 8010    # API 服务（Project/Test Case/Run 四对象）
python scripts/d4_verify.py            # POST /projects → /test-cases → /runs → 轮询 GET /runs/{id}

# 7. 跑 D5：Run Detail 页（时间线 + 截图轮询）+ 购物车 stretch（另开一个终端）
npm --prefix frontend run dev           # 前端 dev server（http://localhost:5173）
python scripts/d5_demo.py               # 完整演示：API 创建 test case → 发起 run → 轮询结果
python scripts/cart_verify.py           # 购物车 stretch 闭环（products→cart→checkout→success）

# 8. 前端自检（每次改动前端后必跑：真实浏览器打开页面验证渲染与交互）
python scripts/fe_check.py              # 检查缩略图尺寸/lightbox 开合/旧版 JS 渲染等
```

> v2.0：不使用现成 Browser Agent（Browser Use）；Agent 编排基于 **LangGraph 循环图**（Observe→Decide→Act→Evaluate），BrowserAdapter 为确定性执行层（Playwright），QA 领域层（Observation / Action Schema / 断言 / 恢复语义）全部自研。
> MVP runtime：后台线程 + 轮询 status，不引 Celery/Redis；进程挂掉 Run 丢失可接受（DB 为 `web_test_agent.db`，已被 .gitignore）。

## 目录结构

```
backend/
  contracts.py          # PageSnapshot / Action / Assertion 契约
  llm.py                # LLM 决策层（OpenAI 兼容，可切 provider）
  browser_adapter.py    # 浏览器接口（observe/click/input/断言），Playwright 实现
  runtime.py            # QA Runtime：LangGraph 循环图（observe→decide→act→evaluate + 护栏 + finish gate）
  rules.py              # 决策函数工厂：LLM 优先 + 规则 stub 回退（d2/d3/API 共用）
  db.py                 # SQLite 连接 + 四对象 schema（projects/test_cases/runs/run_steps）
  run_service.py        # Run 服务层：CRUD + 后台线程执行 QARuntime（MVP runtime）
  api.py                # FastAPI 路由（Project/Test Case/Run 四对象 API）
demo_site/              # 被测对象：静态多页 demo 站（login/products/cart/checkout/success + /reset）
test_cases/             # Test Case 配置（JSON，D4 起从 SQLite 读取）
frontend/               # Run 管理页：Vite + React + TS（Runs 列表 + Run Detail 时间线/截图轮询）
scripts/
  d1_verify.py          # D1 闭环验收脚本（observe→决策→执行→重观察）
  d2_verify.py          # D2 验收脚本（QA Runtime 跑登录 golden path：LLM 决策 + finish gate 断言）
  d3_verify.py          # D3 验收脚本（失败恢复 + 从 test_case 读取配置，--fault 故障注入演示）
  d4_verify.py          # D4 验收脚本（API：POST /runs + 轮询 GET /runs/{id} 返回 steps/截图/结果）
  cart_verify.py        # 购物车 stretch（products→cart→checkout→success，规则/LLM 均可）
  d5_demo.py            # D5 完整演示（API 全流程 + 前端 Run Detail 展示）
```
