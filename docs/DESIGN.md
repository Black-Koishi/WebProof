# 设计决策与权衡（Design Decisions）

> 面试核心文档：**每个关键设计为什么这么做、当时有什么替代方案、代价是什么**。
> 按"决策 → 动机 → 权衡 → 当前实现位置"组织。

---

## D1. 不用 Browser Use / 现成浏览器 Agent

**决策**：底层只用 Playwright 这类"确定性控制库"，Agent 的观察、决策、恢复、护栏、判定全部自研。

**动机**：如果直接套用 Browser Use，项目核心会退化成"给别人的 Agent 套一个 QA 壳"，被问到"去掉 Browser Use 后你自己做了什么"时只剩 CRUD。我们做的是一个**受限但自研的 QA Browser Agent**。

**权衡**：
- 失去通用 Agent 的开箱能力（复杂任务处理），换来对动作、观察、判定边界的完全控制——而这正是 QA 场景需要的：动作必须白名单化、结果必须可判定、行为必须可追溯。
- 定位刻意收窄：**通用浏览器 Agent 是 Browser Use 的战场；我们做"把可控的 Agent Loop 与 QA 领域层结合"**。

**实现**：`backend/reasoning/decision.py`、`backend/domain/contracts.py`（Action 白名单）、`backend/services/runtime.py`。

---

## D2. 执行与判断分离（planner / judge 解耦）

**决策**：决定"下一步做什么"的执行器（planner）与决定"测试是否通过"的判断器（judge）是**两次独立的 LLM 调用**，前者绝不产出最终判定。

**动机**：AI 测试最怕"Agent 自说自话"——自己操作、自己宣布成功。执行器有路径依赖（它记得自己做了什么），判断器必须基于**独立视角的页面事实**。

**权衡**：
- 多一次模型调用（成本 + 延迟），换来判定的可信度。
- 判断器看不到 Agent 的结论性声明（completion_claim / verdict），但**可以看到执行动作记录**（scroll → click → finish 的客观序列）——这是后来演进的结果：早期判断器只看最终页面事实，导致"滚动定位"这类过程性目标置信度不足（0.60 被送复核）；加入执行记录后判断器能理解过程、与事实相互印证，置信度提升到 0.80 自动通过。**独立性体现在"不看结论、看过程"，而不是"什么都不知道"**。

**实现**：`backend/services/evaluation.py`（_final_gate）、`backend/reasoning/llm.py`（evaluate_semantic）、`backend/reasoning/prompts.py`。

---

## D3. 证据 = 溯源（provenance），不是文本匹配

**决策**：一切判定依据必须是"可核验的引用"：Agent 的 `evidence_refs` 指向真实观察（`obs#N element#M`），系统逐条解析核验；判断器引用的 `fact_ids` 必须是已解析事实的子集。

**动机**：
- 文本匹配无法防止"模型编造证据"——LLM 很容易把"页面里应该有"写成"页面里出现了"。
- 观察是**不可变记录**（一次运行一份），引用指向它就能永久复核，像审计日志一样。

**权衡**：Agent 必须遵守严格的引用格式（prompt 强约束），初期模型输出不合规时会被 REVIEW——这是**有意的严格**：宁可多送复核，不接受编造证据。对应的失败码 `INSUFFICIENT_EVIDENCE`。

**实现**：`backend/reasoning/evidence.py`（EvidenceLedger）、`backend/reasoning/prompts.py`（规则 8/10：证据格式与完成声明一致）。

---

## D4. REVIEW 兜底：承认不确定性

**决策**：系统明确三种状态 PASS / FAIL / **REVIEW**。无法自动得出可靠结论时，不硬猜，送人工复核。

**触发条件**（`VerdictEngine.fuse` 融合表，确定性写死）：
- 模型错误（MODEL_ERROR）
- 证据引用无法核验 / 判断引用了未解析的事实（INSUFFICIENT_EVIDENCE）
- 置信度低于门槛（0.75）
- 执行过程与独立判断方向冲突（ACTION_JUDGMENT_CONFLICT / INCOMPLETE_STEPS）
- 空间任务缺少可信视觉核验（VISUAL_CAPABILITY_REQUIRED）
- 触达护栏（GUARD_EXHAUSTED：步数 / 超时 / LLM 调用上限）
- 确定性校验失败属于 FAIL 而非 REVIEW（代码级事实，无需人工）

**权衡**：REVIEW 占比过高会让产品"总要人看"；过低则引入误判。当前策略是**分层门槛**：确定性校验无条件 FAIL；判断可信时自动结案；边界情况（执行与判断一致但置信度 0.6–0.75）放宽自动结案，方向不一致或证据不足则必须人工。同时 REVIEW 页面展示完整依据（机器判断、执行过程、信号行），让人能高效裁决。

**实现**：`backend/reasoning/judgment.py`、`frontend/src/pages/RunDetailPage.tsx`（复核面板）。

---

## D5. 置信度门槛与"执行一致"豁免

**决策**：基础门槛 0.75；当**执行过程结论与独立判断方向一致**（PASS↔achieved、FAIL↔blocked）且证据有效时，门槛放宽到 0.6。

**动机**：实测中"执行完成 + 判断 PASS 但置信度 0.6–0.7"的案例全部是低质量 review（如 809：Agent 已滚动定位到目标，判断器只因看不到过程给 0.60）。两份独立证据（执行记录 + 页面事实）相互印证时，低一点置信度也可信；方向冲突时必须保持高门槛。

**权衡**：0.6 是最低自动结案线，低于它即使一致也送复核；放宽只作用于"双向印证"场景，不降低冲突场景的门槛。

**实现**：`backend/reasoning/judgment.py`（agreed_confidence_threshold）、`backend/services/evaluation.py`（action_agrees 计算）。

---

## D6. 观察 ID：元素索引是瞬态的，观测是永久的

**决策**：每轮观察分配递增的 `observation_id`；证据引用用 `(observation_id, element_index)` 组合。

**动机**：页面上元素索引每轮都会变（DOM 增删、顺序变化），单用 index 不可追溯。观察 ID 让"当时的页面状态"成为不可变锚点——类似数据库里"快照版本 + 行号"的语义。

**实现**：`backend/services/runtime.py`（_observe）、`backend/domain/contracts.py`（EvidenceRef）。

---

## D7. 视觉按需升级 + 预算护栏

**决策**：默认走 DOM 决策（便宜、稳定）；CapabilityRouter 按需升级到视觉：目标含空间语义（颜色/位置/拖拽/Canvas）、连续动作失败、页面停滞。视觉调用有预算：决策层 5 次，第 6 次预留给**独立视觉裁决**。

**动机**：全部走视觉成本高且慢；全部走 DOM 无法处理空间任务。按需升级在成本与能力间取平衡。预算护栏防止视觉调用失控（曾出现静态大页面滚动被误判停滞 → 切视觉 → 5 次预算烧完 → 盲目 uncertain 的问题，通过"滚动探索不计停滞"修复）。

**权衡**：视觉预算耗尽时回退 DOM 继续决策（工具限制不等于证据不足），独立裁决预算始终保留。

**实现**：`backend/reasoning/capabilities.py`、`backend/reasoning/decision.py`、`backend/services/runtime.py`（停滞检测）。

---

## D8. LangGraph：编排交给框架，领域逻辑自持

**决策**：Agent 循环用 LangGraph StateGraph（observe→decide→act→evaluate + 条件边），领域逻辑（快照、动作、断言、恢复语义）不依赖框架，`AgentState` 是纯 dataclass。

**动机**：
- 循环图 + 条件路由 + 递归上限由框架保证，避免手写 while 循环的状态机易碎问题；
- 领域层保持框架无关，将来换编排实现（或纯函数测试）成本低；
- 一个已知教训：LangGraph 1.x 节点内 mutate 不写回，必须显式返回 updates dict——这是用框架的典型成本，通过统一节点返回规范规避。

**实现**：`backend/services/runtime.py`、`backend/domain/state.py`。

---

## D9. SQLite + 单写者锁：单机场景的正确选择

**决策**：持久化用 SQLite 单文件 + 全局写锁串行化写入，不用 PostgreSQL。

**动机**：单机、单实例、低频小写（每步一条 + 结果写回），正是 SQLite 的主场：零运维、文件即备份、查询走索引足够。服务型数据库在此量级没有收益，反而引入连接池/权限/备份运维负担。

**权衡**：多实例/多进程并发写会撞 SQLite 文件锁——这是有意的边界：**当前架构明确单实例**；将来若多实例部署，数据访问已收敛在 `persistence/sqlite`，替换成本可控。

**实现**：`backend/persistence/sqlite/database.py`（连接与写锁）、`schema.py`（迁移）、各 Store/Query Module（写入与聚合查询）。

---

## D10. 历史一致性：不可变快照

**决策**：运行开始时把用例配置复制为 `tc_snapshot`（不可变），项目/用例后续编辑只影响新运行。

**动机**：测试结果必须对应"当时测的配置"——否则回溯历史结果时，配置已变，结论无法复现。快照是 QA 领域"审计可复现性"的基本要求。

**实现**：`backend/services/run_executor.py`（快照装配）、runs.tc_snapshot_json。

---

## D11. 实时落库 + 轮询展示

**决策**：每一步动作/语义状态实时写 `run_steps`，前端短轮询（1.8s–15s 按页面）拉取；不引入 WebSocket。

**动机**：运行是可观测的（用户看到 Agent 正在做什么），失败现场随时可查。轮询在单用户量级足够简单可靠；WebSocket 的推送收益在此场景不明显，属过早优化。

**权衡**：轮询有少量无效请求；配合 SQLite 读不锁写，4s 轮询期间写入无感知。

**实现**：`backend/services/run_executor.py`（make_step_persister / make_phase_persister）、前端各页面轮询。

---

## D12. 失败恢复：重新观察再决策，绝不盲重试

**决策**：动作失败 → 回到"观察"拿最新页面 → 带着失败信息重新决策；单步最多恢复 3 次。

**动机**：QA 场景里"重复点击/重复提交"会产生真实副作用（重复下单、重复删除）。传统脚本重试是"再执行一次"，这里重试是"再看一眼、再想一次"——把失败当成新信息而非旧动作的重放。

**实现**：`backend/services/runtime.py`（_route_after_act / recovery 记录）、`backend/domain/state.py`（consecutive_failures / retry_count）。
