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
```

> v1.1：不使用现成 Browser Agent（Browser Use），Agent Loop 自研，Playwright 只做确定性执行层。

## 目录结构

```
backend/
  contracts.py          # PageSnapshot / Action / Assertion 契约
  llm.py                # LLM 决策层（OpenAI 兼容，可切 provider）
  browser_adapter.py    # 浏览器接口（observe/click/input/断言），Playwright 实现
  runtime.py            # QA Runtime：Agent 主循环（观察→决策→执行→记录 + 护栏 + finish gate）
demo_site/              # 被测对象：静态多页 demo 站（login/products/cart/checkout/success + /reset）
scripts/
  d1_verify.py          # D1 闭环验收脚本（observe→决策→执行→重观察）
  d2_verify.py          # D2 验收脚本（QA Runtime 跑登录 golden path：LLM 决策 + finish gate 断言）
```
