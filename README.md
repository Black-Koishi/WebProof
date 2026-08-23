# Web Test Agent

**用自然语言描述测试目标，由 AI Agent 自主驱动浏览器执行，并以"可核验证据链 + 确定性否决 + 独立裁决"保证可信度的 Web 回归测试平台。**

> 你告诉它「帮我测试这个功能」，它会自己打开浏览器把功能走一遍，然后告诉你到底有没有问题——而不是让你写 Playwright 代码、维护选择器。

```text
输入： 网站地址 + 一句自然语言测试目标 + （可选）确定性断言
        ↓
执行：  Agent 观察页面 → 决策动作 → 执行 → 失败则重新观察再决策（自适应恢复）
        ↓
判定：  确定性断言一票否决 → 独立 AI 裁决 → 置信度不足/证据冲突 → 人工复核
输出：  PASS / FAIL / REVIEW + 完整执行轨迹 + 每步截图 + 可溯源证据链
```

## 为什么做这个

传统自动化测试有两个门槛：**要写代码**（选择器、等待、断言）和**要维护**（页面一重构脚本就崩）。这个项目把门槛降低到"用一句话描述验证什么"——Agent 实时观察页面、自主决定怎么操作，页面元素变了也能通过重新观察自适应恢复。

它不是通用的浏览器 Agent（如 Browser Use 的换皮），而是一个**受限、可控、专门为 Web QA 服务**的 Agent：动作白名单、强制护栏、确定性判定、失败可追溯。**可控性是这个项目的边界设计。**

## 核心设计：可信度三角

AI 测试最大的问题是"凭什么相信它说的通过"。本项目用三层机制回答：

1. **确定性断言否决** — 代码级规则（URL 包含 / 文本可见 / 元素可见）由 Playwright 直接执行，一票否决，LLM 无权推翻明确失败。
2. **独立裁决** — 最终判定由独立的 LLM 判断器完成，与执行决策器（planner）完全解耦：判断器看不到 Agent 的结论性声明，只看页面事实与执行动作记录，防止"自说自话"。
3. **可溯源证据链** — 一切结论必须引用真实观察记录（`obs#N element#M`），系统逐条核验引用是否真实存在，不是文本匹配；无法核验的引用直接判 REVIEW。

**兜底：REVIEW 状态。** 当置信度不足、执行与判断冲突、证据无法核验、模型出错、触达护栏时，系统明确承认"无法自动得出可靠结论"，交给人工复核，并展示完整的判断依据与失败分类（failure code）。

## 功能总览

- **工作台**：按 24 小时 / 7 天 / 30 天查看结果，运行中与待复核独立展示，实时刷新。
- **项目管理**：项目 / 测试用例的新建、编辑、复制、归档、恢复与版本记录；历史快照不可变，编辑只影响后续运行。
- **运行中心**：单次与批量任务的统一列表与详情；批量支持并发度、逐用例运行限制、运行中按状态筛选；实时进度与已运行时长。
- **运行详情**：实时执行阶段、步骤轨迹、页面证据截图、独立语义/视觉裁决、确定性校验结果、人工复核。
- **按需视觉**：普通表单走 DOM 决策（便宜）；空间 / 颜色 / Canvas / 拖拽 / 停滞场景按需升级视觉决策，视觉调用有预算护栏。
- **模型设置**：Agent 与视觉模型分别配置（OpenAI 兼容 / Anthropic 兼容接口协议显式选择），密钥只存服务端并脱敏返回。

## 架构速览

```text
frontend/  React + Vite + antd（构建产物由 FastAPI 托管）
backend/
  api/                 FastAPI 应用装配、分业务路由、错误映射与 SPA 托管
  application/         项目、运行任务、复核和工作台应用用例
  services/            运行调度、LangGraph 编排、最终判定与模型设置
  execution/           页面观察跟踪与确定性动作执行
  reasoning/           模型调用与结构化输出（llm / model_calls）、提示词（prompts）、
                       独立判定引擎（judgment）、证据溯源（evidence）、
                       决策适配（decision：DOM/视觉路由）与生产决策装配（decision_factory）
  persistence/sqlite/  数据库连接、迁移、领域写入与查询投影
  infra/               Playwright 浏览器适配
  domain/              数据契约、运行任务状态与领域错误
demo_site/             本地被测演示站
scripts/support/       仅供开发验证脚本使用的演示规则
tests/                 产品集成测试（临时库，不碰业务数据）
```

完整说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)；关键设计决策与权衡见 [docs/DESIGN.md](docs/DESIGN.md)；产品定位见 [docs/PRD.md](docs/PRD.md)。

## 本地启动

```bash
pip install -r requirements.txt
playwright install chromium
npm --prefix frontend install
npm --prefix frontend run build
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8010
```

打开 `http://127.0.0.1:8010`，在「设置」里配置 Agent 模型后即可创建项目与运行测试。开发前端时可用 `npm --prefix frontend run dev`。

### LangSmith 可观测性（可选）

项目支持把一次测试的 LangGraph 节点和嵌套模型调用记录到 LangSmith。默认关闭；
在 `.env` 中设置以下变量后生效：

```env
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=lsv2_xxx
LANGSMITH_PROJECT=web-test-agent-dev
LANGSMITH_TRACING_SAMPLING_RATE=1.0
```

每次 Trace 使用 `local_run_id` 与本地运行记录关联。上传前会自动移除截图 Base64、
API Key、密码和 secret 类字段。如需完全隐藏 Prompt 或模型输出，可设置
`LANGSMITH_HIDE_INPUTS=true` 或 `LANGSMITH_HIDE_OUTPUTS=true`。完整可选项见 [`.env.example`](.env.example)。

## 验证

```bash
python -m pytest tests -q
npm --prefix frontend run build
python -m compileall -q backend
```

集成测试使用临时 SQLite，覆盖旧库迁移、快照、逐测试限制、取消、归档恢复、人工复核、统计周期、模型阻塞、密钥脱敏、API 与 SPA 深链接，不会改写本地业务数据库。

## 目录

```text
backend/
  api/                 FastAPI 路由与前端托管
  application/         应用用例与事务边界
  domain/              Agent 状态、数据契约和运行任务规则
  execution/           观察与动作执行 Module
  persistence/sqlite/  SQLite 持久化与增量迁移
  infra/               外部适配器与旧入口兼容
  reasoning/           模型调用、提示词、判定引擎、证据溯源、决策路由
  evals/               MiniWoB + 本地业务流程评测与验收报告
  services/            运行调度、编排、评估与模型设置
frontend/
  src/components/      公共布局、弹窗和状态组件
  src/pages/           工作台、项目、测试、运行中心、运行详情和设置
demo_site/             本地被测演示站
tests/                 不接触业务库的产品集成测试
docs/                  PRD / 架构 / 设计决策
```
