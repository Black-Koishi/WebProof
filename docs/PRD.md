# WebProof 产品需求文档（PRD）

> **一句话**：一个会自己操作网页的 AI 测试工程师。
> 用户只需给出「网站地址 + 测试目标 + 成功条件」，AI 自主操作浏览器完成测试，
> 最终给出可验证的 PASS / FAIL 结果，并留下完整执行轨迹、截图与失败现场。

---

## 1. 产品定位

- **不是**「帮你写测试代码」的工具
- **不是**普通的 / 通用的 Browser Agent
- **是**一个**受限、可控、专门为 Web QA 服务的 Browser Agent**

核心用途：

> 用户只需要给出一个网站地址和测试目标，AI 就能自己操作浏览器完成测试，
> 并最终给出可验证的 PASS / FAIL 结果。

---

## 2. 用户怎么用

用户有一个电商网站，创建一个测试任务：

```
网站地址：  http://localhost:3000
测试目标：  登录账号，把一个商品加入购物车，然后完成下单
成功条件：  最终 URL 包含 /order-success
           页面出现 "Order created"
```

点击 **Run Test**，之后不用再操作，AI 自己完成测试。

关键设计：**用户描述「验证什么」，Agent 自己决定「怎么操作」**。

---

## 3. AI 实际做什么（核心循环）

它像真人一样操作网页：

```
打开网站 → 观察当前页面 → 发现 Login → 点击 Login
→ 找到 Email 输入框 → 输入账号 → 找到 Password → 输入密码 → 点击 Sign in
→ 观察登录后页面 → 找到商品 → 点击商品 → 加入购物车 → 进入 Checkout
→ 提交订单 → 发现成功页面 → 认为任务完成
```

**最重要的一点**：AI 自己认为完成，不代表测试 PASS。

最终裁决分两层，最终至少三种状态：**PASS / FAIL / REVIEW**：

```
Agent action=finish（只表示「操作阶段结束，进入验收」，永远不代表 PASS）
        ↓
执行 Deterministic Assertions（硬约束，代码执行）
        ↓
是否存在硬断言失败？
     ├─ 是 → FAIL（LLM 无权改成 PASS）
     └─ 否
          ↓
     是否配置 Semantic Assertions？
          ├─ 否 → PASS
          └─ 是 → LLM Semantic Evaluator
                   ├─ PASS   → PASS
                   ├─ FAIL   → FAIL
                   └─ REVIEW → REVIEW（需人工确认）
```

判定表（写死）：

| 硬断言 | 语义断言 | 最终结果 |
|---|---|---|
| FAIL | 任意 | **FAIL** |
| PASS | 无 | **PASS** |
| PASS | PASS | **PASS** |
| PASS | FAIL | **FAIL** |
| PASS | REVIEW | **REVIEW** |

原则：**代码负责事实，LLM 负责语义**。两者都是正式判据，
但确定性规则优先级更高（LLM 不能推翻硬约束的明确失败，硬约束也不能
独占判负权）。语义评估器输出固定结构化结果，不做自由文本猜判：

```json
{"verdict": "PASS|FAIL|REVIEW", "confidence": 0.92,
 "reason": "简短理由", "evidence": ["来自页面实际文本/DOM 的证据"]}
```

例：硬断言只有 `URL contains /order-result`，页面显示「订单提交失败，库存不足」——
硬断言 ✓ 但语义断言「页面必须明确表示订单已成功创建」判定 FAIL → 最终 **FAIL**。

---

## 4. 运行过程中用户看到什么

最核心页面是 **Test Run 页**，运行时实时看到：

```
Test Run #1027
Status: RUNNING

目标：登录 → 加入购物车 → 完成订单

Agent Timeline
────────────────────
✓ 打开首页
✓ 找到 Login
✓ 点击 Login
✓ 输入 Email
✓ 输入 Password
✓ 点击 Sign in
✗ 没找到 Products
↻ 重新观察页面
✓ 发现导航名称其实是 Shop
✓ 点击 Shop
▶ 正在搜索商品……
```

旁边/下面显示当前浏览器截图。用户能看到 **AI 现在做到哪一步了**，
而不是点一下按钮等几十秒只拿到一个最终答案。

---

## 5. 遇到失败怎么办（自适应恢复）

与普通自动化测试最大的区别之一。假设网站原来叫 `Login`，后来改成 `Sign in`：

- 传统脚本写死「点击 Login」→ 直接失败
- 本 Agent：`尝试操作 → 失败 → 重新观察现在的网页 → 根据新页面状态重新判断 → 发现 Sign in → 继续`

即：**观察 → 决策 → 行动 → 根据结果重新决策**，不是完全写死的脚本。

**护栏（不无限乱试）**：

```
最多 25 个动作
单个步骤最多恢复 3 次
最长运行 120 秒
```

超过后自动结束并保存失败现场。

---

## 6. 测试结束后得到什么

不是一句 `Test failed`，而是一份完整运行记录：

```
Result: PASS / FAIL / REVIEW

Assertions
  ✓ URL contains "/order-success"          ← 硬约束（代码执行）
  ✓ Text "Order created" visible
  PASS "页面明确表示订单已成功创建" (0.97)   ← 语义断言（LLM 裁决）
     evidence: "Order created successfully"

Execution Timeline
  1. Navigate /
  2. Click Login
  3. Input Email
  4. Input Password
  5. Click Sign in
  6. Click Shop
  7. Click Product
  8. Click Add to cart
  ...

Recovery
  Step 6: Agent initially failed to locate Products.
          Re-observed page and selected: "Shop"

Artifacts
  Screenshot 1 / Screenshot 2 / Final Screenshot
```

失败时：

```
Result: FAIL
Reason: Expected text "Order created" was not found.
Last URL: /checkout
Last Screenshot: [...]
Agent stopped after: 3 retries
```

即：**自动测试 + 执行录像 + 调试报告**。

---

## 7. 核心对象（四层）

| 对象 | 含义 | 示例 |
|---|---|---|
| **Project** | 一个被测试的网站 | SauceDemo / 内部管理后台 / 本地演示站 |
| **Test Case** | 某个具体测试目标（名字 + Start URL + 自然语言目标 + Assertions） | 登录测试 / 注册测试 / 创建订单测试 |
| **Test Run** | 某一次真正执行 | 登录测试在 2026-08-19 18:30 跑了一次 |
| **Result** | 这次 Run 的 PASS/FAIL + 步骤/截图/错误/耗时/恢复过程 | — |

同一个 Test Case 可运行多次，形成 History。

---

## 8. 页面结构

**首页**（测试管理平台，不是聊天软件）：

```
WebProof
Projects
  ────────────────
  SauceDemo    3 Test Cases  Latest: 3/3 Passed
  Demo Shop    8 Test Cases  Latest: 8/8 Passed
  [ New Project ]
```

点进 Project → Test Cases 列表（✓/✗ 最近状态）→ 点进单个 Test：

```
购物车流程测试
  Goal: 登录后将指定商品加入购物车，并确认商品名称和数量正确。
  Assertions: - URL contains /cart  - text "Sauce Labs Backpack" visible
  [ Run Test ]
  History: #1032 PASS  #1024 PASS  #1018 FAIL
```

---

## 9. 产品解决什么问题（定位三角）

```
传统 Playwright          ← 非常确定、非常稳定，但所有步骤人工写
        ↓
本 QA Agent              ← 目标自然语言描述，操作路径由 AI 自主决定，
                           结果仍由确定性规则验证
        ↓
通用 Browser Agent       ← 什么网页任务都想做，自由度最高，但可控性最低
```

本产品**刻意不做最下面那个**。

---

## 10. 与通用 Browser Agent 的边界

- WebProof 不依赖 Browser Use，底层只使用 Playwright 这类确定性浏览器控制工具
- Playwright 不告诉你「下一步点 Shop」，它只会执行「点这个元素」
- WebProof 自行实现并维护以下 QA 领域能力：
  - 怎么观察页面 / 给大模型看什么
  - 怎么选择动作 / 怎么处理失败
  - 什么时候停止 / 怎么限制 Agent
  - 怎么验证结果

---

## 11. 产品摘要

> 这是一个 AI 自主 Web 测试平台。用户通过自然语言描述测试目标和确定性成功条件，
> Agent 自主观察网页并通过浏览器执行点击、输入、导航等操作，遇到失败后根据最新
> 页面状态重新决策，最终由确定性断言判断 PASS/FAIL，同时保存完整执行轨迹、截图和失败现场。

更通俗：**你告诉它「帮我测试这个功能」，它会自己打开浏览器把功能走一遍，然后告诉你到底有没有问题。**

---

## 12. 当前实现对齐状态（roadmap）

| PRD 能力 | 状态 |
|---|---|
| 四对象模型 + SQLite + API | ✅ 已实现 |
| 自然语言目标 + 确定性断言（final gate） | ✅ 已实现 |
| LangGraph 循环图：观察→决策→行动→失败重观察再决策 | ✅ 已实现 |
| 护栏（25 步 / 3 恢复 / 120s） | ✅ 已实现 |
| Run Detail 实时轮询 + 轨迹 + 截图 | ✅ 已实现 |
| 新建 Test Case 表单 | ✅ 已实现 |
| 首页 Projects 中心（卡片 + 统计） | ✅ 已实现（2026-08-19） |
| Project → Test Cases → Test 详情三级导航 + History | ✅ 已实现（2026-08-19） |
| Project 存网站地址（base_url，任意被测网站） | ✅ 已实现（2026-08-19，老库自动迁移） |
| 报告 Recovery 段落 + Last URL / Last Screenshot / stopped-after-N-retries | ✅ 已实现（2026-08-19） |
| 每步截图 | ✅ 已实现（2026-08-19，run_N_stepX.png 内嵌时间线） |
