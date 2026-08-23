# WebProof

> **不是让 Agent 说测试通过，而是让证据证明它通过。**

用自然语言描述 Web 测试目标，由 AI 自主驱动浏览器执行，并通过确定性断言、独立裁决与可溯源证据输出 `PASS`、`FAIL` 或 `REVIEW`。

![WebProof 运行详情：执行计划、页面证据与最终裁决](docs/assets/webproof-run-detail.png)

上图为 WebProof 在 SauceDemo（Swag Labs）完成“登录 → 加购 → 验证购物车”的真实运行记录。

## 核心能力

- **自主执行**：根据实时页面观察规划并执行操作，页面变化后重新观察和决策，无需编写 Playwright 脚本或长期维护选择器。
- **证据化裁决**：确定性断言负责明确否决，独立判断器只依据原始页面事实和执行记录给出结论，证据不足时进入人工复核。
- **失败可追溯**：保存完整动作轨迹、逐步截图、结构化证据引用和失败分类，能够还原 Agent 做了什么、看到了什么、为何这样判断。

## 工作方式

`自然语言目标 → Observe / Decide / Act → 确定性校验与独立裁决 → PASS / FAIL / REVIEW`

## 快速开始

```bash
git clone https://github.com/Black-Koishi/WebProof.git
cd WebProof
pip install -r requirements.txt
playwright install chromium
npm --prefix frontend install
npm --prefix frontend run build
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8010
```

打开 `http://127.0.0.1:8010`，在「设置」中配置 Agent 模型后，即可创建项目、用自然语言定义测试目标并运行测试。

## 技术栈

`FastAPI · LangGraph · Playwright · React · SQLite`

可选接入 LangSmith 追踪 LangGraph 节点和模型调用；配置方式见 [`.env.example`](.env.example)。

## 验证

```bash
python -m pytest -q
npm --prefix frontend run build
python -m compileall -q backend
```

## 文档

- [产品定义](docs/PRD.md)
- [系统架构](docs/ARCHITECTURE.md)
- [设计决策](docs/DESIGN.md)
- [环境变量示例](.env.example)
