# 架构说明（Architecture）

> 本文档描述**当前实现**的系统架构。产品定位与愿景见 [PRD.md](PRD.md)，关键设计决策的动机与权衡见 [DESIGN.md](DESIGN.md)。

## 1. 系统分层

```text
┌────────────────────────────────────────────────────────────┐
│ frontend/  React SPA（Vite + antd）                         │
│   页面：工作台 / 项目管理 / 运行中心 / 运行详情 / 设置        │
│   轮询：运行详情 1.8s、任务页 2s、运行中心 4s、仪表盘 15s     │
└──────────────────────────┬─────────────────────────────────┘
                           │ HTTP /api/*
┌──────────────────────────▼─────────────────────────────────┐
│ backend/api/routes.py   FastAPI                            │
│   业务路由 /api/* + SPA 静态托管（构建产物 + 深链接回退）     │
└──────────────────────────┬─────────────────────────────────┘
┌──────────────────────────▼─────────────────────────────────┐
│ backend/services/  业务与运行调度                           │
│   run_service       项目/用例/运行任务的 CRUD 与聚合序列化   │
│   batch_executor    批量任务并发调度（线程池 + 写锁）        │
│   run_executor      单次执行的装配：快照配置 → 驱动运行 →    │
│                     结果/指标/证据引用落库                  │
│   runtime           QARuntime：LangGraph 状态机（核心循环） │
│   evaluation        FinalGateMixin：最终判定门（独立裁决）  │
│   settings_service  模型配置、客户端工厂、连接测试          │
└──────────────────────────┬─────────────────────────────────┘
┌──────────────────────────▼─────────────────────────────────┐
│ backend/reasoning/  推理与判定                              │
│   capabilities      CapabilityRouter：DOM / 视觉路由        │
│   decision          HybridDecisionAdapter：决策适配与预算    │
│   llm / model_calls 模型客户端、结构化输出协商（JSON Schema│
│                     / function calling / JSON mode）        │
│   prompts           决策 / 视觉 / 语义裁决提示词与证据规则   │
│   judgment          VerdictEngine：确定性融合判定表          │
│   evidence          EvidenceLedger：证据引用溯源核验         │
│   rules             规则回退 stub（无模型时可用）            │
└──────────────────────────┬─────────────────────────────────┘
┌──────────────────────────▼─────────────────────────────────┐
│ backend/infra/    基础设施                                  │
│   db               SQLite（单写者锁 + 迁移）                 │
│   browser_adapter  Playwright 浏览器适配（观察/动作/断言/截图）│
└──────────────────────────┬─────────────────────────────────┘
┌──────────────────────────▼─────────────────────────────────┐
│ 被测目标站点（本地 demo_site 或任意公网/内网站点）           │
└────────────────────────────────────────────────────────────┘
```

## 2. 核心循环：Observe → Decide → Act → Evaluate

一次运行由 `QARuntime`（`services/runtime.py`）驱动，编排用 **LangGraph StateGraph**（v2 起），节点返回 updates dict 写回状态：

```text
START → observe → (decide | end)
              ↓
            decide → act → (observe | evaluate | end)
                              ↓
                          evaluate → END
```

### observe（观察节点）

1. **护栏检查**（每次进入先查）：步数上限（默认 25）、LLM 调用上限（30）、超时（默认 120s，可逐用例覆盖）、单步重试上限（3）、取消标记。任一触顶 → 自动 REVIEW / cancelled 并保存现场截图。
2. 通过 Playwright 抓取 `PageSnapshot`：URL、标题、元素列表（tag/文本/可访问名/几何信息）、正文、弹窗、页面统计（viewports_below 等）。
3. 分配 **observation_id**（自 1 递增，存入不可变观察列表）——证据引用的锚点。
4. 计算**差分**（元素数/正文长度变化，判断滚动是否加载新内容）与**停滞指纹**（URL+元素+正文摘要的哈希，连续不变 → stall_count 递增，用于切换决策策略；滚动探索豁免，见 DESIGN.md）。

### decide（决策节点）

- `CapabilityRouter` 按目标/页面特征路由：含空间词（颜色/位置/拖拽/Canvas）、连续失败、停滞 → **视觉模式**；否则 **DOM 模式**。
- `HybridDecisionAdapter` 调用对应 LLM，输出**结构化 Action**（白名单：navigate / click / click_at / input / press / hover / dblclick / select / upload / drag / drag_path / right_click / scroll / wait / finish）。
- 每轮同时产出语义状态：`state_summary`（对页面的理解）、`plan_progress`（子目标进展，evidence 必须绑定 `obs#N element#M`）、`reason`。
- **模型调用预算**：总 LLM 调用上限 30（预留语义/视觉裁决），视觉调用预算 5（第 6 次预留给独立视觉裁决）；预算耗尽回退 DOM 模式继续决策，而不是盲目 uncertain。

### act（执行节点）

- 执行动作；失败后**重新观察 → 重新决策**（绝不对同一动作盲目重试，防止重复下单/重复删除等真实副作用），单步最多恢复 3 次。
- `finish` 动作只表示"停止操作"，提交 `completion_claim`（achieved / blocked / uncertain），**永远不代表最终判定**——最终判定在 evaluate。

### evaluate（最终判定门，`services/evaluation.py`）

详见下节"判定引擎"。

## 3. 判定引擎（可信度核心）

`FinalGateMixin._final_gate` 顺序执行，`VerdictEngine.fuse` 提供**确定性融合表**：

```text
1. 确定性断言（代码执行）          任一失败 → FAIL（DETERMINISTIC_CHECK_FAILED）
2. 模型错误 / 无语义判断            → REVIEW（MODEL_ERROR / INSUFFICIENT_EVIDENCE）
3. 证据溯源核验（EvidenceLedger）   引用无法核验 → REVIEW
4. 置信度门槛                       < 0.75 → REVIEW；执行与判断方向一致时可放宽到 0.6
5. 执行-判断冲突（plan_conflict）    方向不一致 → REVIEW（显示具体分歧）
6. 空间任务视觉核验                 视觉缺失/低置信/与语义矛盾 → REVIEW
7. 通过                            → PASS / FAIL
```

### 独立裁决（planner/judge 解耦）

- **执行器**（planner）决定"怎么做"，产出动作与完成声明。
- **判断器**（judge）是独立的 LLM 调用，只接收：测试目标、确定性校验结果、从原始观察解析出的**事实**（facts）、以及**执行动作记录**（不含 Agent 的结论性声明）——防止 Agent 自说自话，同时让判断器能理解"过程性目标如何达成"（如多次滚动定位深层元素）。

### 证据链（provenance，非文本匹配）

- Agent 的 `evidence_refs` 必须引用真实观察：`{"observation_id": N, "source_type": "element"|"url"|"title"|"body", "source_id": M, ...}`。
- `EvidenceLedger` 逐条解析到**不可变观察**：body 引用要求 `quote` 是观察正文的逐字片段；element 引用要求元素真实存在。
- 判断器引用的 `fact_ids` 必须是已解析事实的**子集**，否则判 REVIEW。
- 元素索引（index）是瞬态的，但 `(observation_id, element_index)` 组合永久可追溯——这就是观察 ID 存在的意义。

## 4. 一次运行的完整生命周期（数据流）

```text
用户点击运行
  → POST /api/run-tasks：写 test_batches + 逐用例 runs（status=queued）
  → batch_executor：按并发度起线程，每个 run 交给 run_executor
  → run_executor：
      读取用例 → 生成不可变快照 tc_snapshot（历史一致性）
      → QARuntime.run()：导航 → LangGraph 循环
      → 每步实时落库 run_steps（前端轮询可见）
      → 循环结束（finish / 护栏 / 异常）
      → _final_gate：判定 → 写回 runs（status/phase/failure_code/
        metrics/judgment/assertions/截图清单/证据引用解析结果）
  → 前端轮询更新：运行中心 / 任务页 / 运行详情
```

批量任务维度：`test_batches` 聚合子 run 状态 → 任务级 status（running/passed/partial/cancelled）、done_count、result_counts；单次任务与历史遗留 run（batch_id IS NULL）以 `run-{id}` 呈现。

## 5. 数据模型（SQLite）

```text
projects             项目（名称 / base_url / 归档标记）
test_cases           测试用例（start_url / goal / 断言 / max_steps / timeout / revision）
test_case_revisions  用例版本历史（不可变快照）
runs                 单次执行（status / phase / 时间 / duration / metrics /
                     fail_reason / failure_code / judgment_json / assertions_json /
                     tc_snapshot_json / screenshots_json）
run_steps            逐步轨迹（seq / action / 元素 / 观察 ID / URL / 状态 / 语义状态）
test_batches         批量任务（用例列表 / 并发度 / 逐用例配置覆盖 / 聚合状态）
run_reviews          人工复核记录（original_status / verdict / note）
model_settings       模型配置（kind / provider / 协议 / base_url / 密钥脱敏存储）
```

写入通过全局单写者锁串行化（SQLite 单文件），读取无锁；时间统一存本地时间。

## 6. 前端结构

```text
src/pages/
  Dashboard          工作台：结果统计 + 正在运行 + 需关注 + 最近活动
  ProjectsPage       项目管理：列表 + 筛选/搜索 + 归档
  ProjectDetailPage  项目详情：测试用例列表 + 运行/归档/复制
  RunCenterPage      运行中心：单次/批量任务列表 + 类型/状态筛选 + 分页
  RunTaskPage        任务详情：标题/统计/测试用例表（运行中可筛选）
  RunDetailPage      运行详情：三栏（执行计划/步骤 | 页面证据 | 判断与复核）
  SettingsPage       模型设置：Agent / 视觉分别配置 + 协议选择 + 连接测试
```

运行时页面通过短轮询拉取增量状态，展示"已运行时长、执行阶段、逐步轨迹、截图、最终裁决"。
