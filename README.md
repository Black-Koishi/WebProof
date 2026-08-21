# Web Test Agent

本地单用户的 AI 自主 Web 测试平台。配置网站和测试任务后，Agent 会观察页面、执行操作、恢复失败并保存步骤、截图、判定依据与不可变运行快照。

## 当前产品能力

- 工作台：按近 24 小时、7 天、30 天查看正式测试结果，运行中与待处理结果独立展示。
- 项目管理：项目和测试用例的新建、编辑、复制、归档、恢复及版本记录。
- 统一运行任务：单次运行是只有一个子执行的任务；批量任务支持并行度和逐测试运行限制。
- 运行详情：实时执行阶段、步骤、页面证据、独立语义/视觉裁决、确定性校验和人工复核。
- 按需视觉：普通表单继续使用 DOM；空间、颜色、Canvas、拖拽和停滞场景按需升级视觉，并绑定观察 ID 执行坐标动作。
- 模型设置：Agent 与视觉模型分别配置、测试连接；密钥只保存在服务端并始终脱敏返回。
- 历史一致性：项目或测试编辑只影响后续运行，旧运行继续使用创建时的完整快照。

确定性校验只支持三种代码级规则：URL 包含、文本可见、元素可见（CSS 选择器）。它们是测试任务的辅助兜底，不替代测试任务本身。

## 本地启动

```bash
pip install -r requirements.txt
playwright install chromium
npm --prefix frontend install
npm --prefix frontend run build
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8010
```

打开 `http://127.0.0.1:8010`。FastAPI 在同一端口提供 `/api/*` 和构建后的 React 应用，并支持前端深链接刷新。

开发前端时可使用：

```bash
npm --prefix frontend run dev
```

## 验证

```bash
python -m unittest tests.test_product_integration -v
python -m unittest discover -s tests -v
python -m scripts.verify_agent_browser_capabilities
npm --prefix frontend run build
python -m compileall -q backend
```

集成测试使用临时 SQLite，覆盖旧库迁移、快照、逐测试限制、取消、归档恢复、人工复核、统计周期、模型阻塞、密钥脱敏、API 和 SPA 深链接，不会改写本地业务数据库。

完整评测会创建实际运行任务并调用已配置模型。先启动 `demo_site`，再显式运行：

```bash
python -m backend.evals --suite mixed --repeat 2 --concurrency 3 --output artifacts/evals/mixed.json
```

评测以 MiniWoB 环境自身完成信号和 12 个本地确定性流程为 Oracle，报告错误 PASS/FAIL、失败分类、调用与耗时指标，并保存模型摘要、提示词版本和代码版本，不保存密钥。

## 目录

```text
backend/
  api/                 FastAPI 路由与前端托管
  domain/              Agent 状态和数据契约
  infra/               SQLite 与 Playwright 适配器
  reasoning/           模型调用、提示词和开发验证规则
  evals/               MiniWoB + 本地业务流程统一评测与验收报告
  services/            运行调度、执行、评估、业务与模型设置
frontend/
  src/components/      公共布局、弹窗和状态组件
  src/pages/           工作台、项目、测试、运行中心、运行详情和设置
demo_site/             本地被测演示站
tests/                 不接触业务库的产品集成测试
```

完整产品定义见 [docs/PRD.md](docs/PRD.md)。
