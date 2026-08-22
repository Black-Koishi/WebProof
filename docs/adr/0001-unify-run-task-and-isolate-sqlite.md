# ADR 0001: 统一运行任务模型并隔离 SQLite 持久化

**Status:** Accepted

## Context

产品已将单次和批量运行统一为“运行任务”，但旧实现仍由 `run_service.py` 同时承担项目、测试、任务、执行、统计和 SQL，HTTP 路由也集中在单个文件。数据库物理表 `test_batches` 已包含历史数据，直接改名会把领域重构与数据迁移风险绑在一起。

## Decision

- 领域统一使用 **Run Task**，一个任务包含一个或多个 **Test Run**。
- 本轮保留 `test_batches` 物理表名和现有 HTTP 接口；由应用层和查询投影屏蔽旧命名。
- SQL 只允许出现在 `backend/persistence/sqlite`，应用层通过明确的 Store/Query Module 读写。
- 合法执行状态转换和任务聚合规则放在领域层；取消、完成和人工复核使用带前置条件的事务写入。
- HTTP 路由直接调用应用用例和查询投影；SQLite Store 直接调用 `persistence/sqlite/database.py`。
- 重构验证完成后删除 `routes.py`、`run_service.py` 与 `infra/db.py` 三个临时转发 Module。

## Consequences

- 现有数据库、旧脚本和前端接口无需同步迁移。
- 业务规则可脱离 FastAPI 和 SQLite 进行测试，迟到线程覆盖取消结果、复核只写一半等问题由事务边界直接阻止。
- 调用方直接依赖负责该领域行为的深 Module，不再通过全量函数转发 Interface。
- 物理表名暂时与领域术语不同；后续若迁移表名，应作为独立的数据迁移 ADR，不与业务重构同时实施。
