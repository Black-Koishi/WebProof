# AI Web QA

本项目用于定义 Web 测试、发起运行任务，并保存可复核的执行证据与判断结果。

## Language

**Project（项目）**:
一个被测试的网站及其基础地址。

**Test Case（测试用例）**:
一个可编辑、带版本的测试定义。

**Run Task（运行任务）**:
用户发起的一次运行请求，包含一个或多个测试执行。
_Avoid_: Batch、批量任务（单个测试执行也属于运行任务）

**Test Run（测试执行）**:
某个测试用例在一次运行任务中的实际执行。
_Avoid_: Run Task、批次

**Run Step（执行步骤）**:
测试执行过程中发生的一次动作及其证据。

**Snapshot（运行快照）**:
运行任务创建时冻结的项目地址、测试版本、目标、确定性校验和运行限制。

**Review（人工复核）**:
对待复核测试执行进行人工结案并保留审计记录。

## Relationships

- 一个 **Project** 包含零个或多个 **Test Case**
- 一个 **Run Task** 包含一个或多个 **Test Run**
- 一个 **Test Run** 引用一份不可变 **Snapshot**，并包含零个或多个 **Run Step**
- 一个待复核 **Test Run** 最多形成一个当前有效的 **Review** 结论

## Example dialogue

> **开发者：** 单次运行是否还要创建批次？
> **领域负责人：** 不创建“批次”概念；它是一项只包含一个 Test Run 的 Run Task。

## Flagged ambiguities

- “运行”曾同时表示 **Run Task** 和 **Test Run**；界面按上下文使用，代码中必须明确区分。
- `test_batches` 是历史存储名称，不代表当前领域仍区分单次与批量。
