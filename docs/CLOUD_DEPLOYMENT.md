# 面试演示云部署

## 当前运行方式：本机运行，服务器转发（2026-10-01）

现已切换：Nginx 仍在 `114.55.113.111:80` 提供原路径和 Basic Auth；三个 SSH 反向端口仅监听云端 loopback，分别转发本机 `18010`（WebProof）、`18011`（智采 API）、`18012`（智采静态页面）。两个应用、Chromium、数据库和 Mailpit 都在本机运行。

- 独立演示目录：`D:\projects\web-test-agent\temp\local-demo`。其中数据、模型配置及邮件库来自用户授权的云端快照；不使用本地原有业务数据库。此目录被 Git 忽略，ACL 仅授权本机用户、运行账户和 SYSTEM。
- 启动：双击根目录 `start-interview-demo.cmd`，或运行 `powershell -File .\start-interview-demo.ps1 start`。
- 查看状态：`powershell -File .\start-interview-demo.ps1 status`。停止：`powershell -File .\start-interview-demo.ps1 stop`。
- 后台管理器 `deploy/interview/local-supervisor.py` 管理各子进程及 SSH 自动重连。日志在演示目录内；不需要保持终端窗口打开。运行期间阻止空闲休眠，但无法防止主动关机、注销、手动睡眠或断网。重启电脑后需再次启动。
- 模拟邮件行为保持原样：Mailpit 本机 `1025/8025`，无外部投递；新增 18 封邮件保留。
- 云端 `interview-webproof`、`interview-zhicai`、`interview-mailpit` 已停止并禁用自动启动；保留原发布目录。当前 Nginx 配置对应 `deploy/interview/nginx-local-forward.conf`。
- 验证：公网原页面及密码保护正常；WebProof 真实浏览器测试 #67 passed（32.53 秒）；智采重新生成订单 #5002 中文 PDF，并成功通过本机 Mailpit 发送带 PDF 附件的邮件。云端内存使用约 603 MiB、可用约 844 MiB（检查时快照）。

需要恢复云端运行时：先停止本地演示并备份迁移后新增的数据库、截图、PDF 和 Mailpit 邮件，再决定是否将增量同步回云端。直接切回旧云端数据库不会包含迁移后的新记录。原 Nginx 配置位于 `/opt/interview/local-migration-final/nginx-cloud.conf`；恢复该配置并通过 `nginx -t` 后，启动并启用三个原服务，再重载 Nginx。

下文为此前云端运行部署记录，服务启用状态以本节为准。

部署日期：2026-10-01。服务器：114.55.113.111，Ubuntu 22.04，2 核，约 1.6 GiB 内存。

## 访问入口

- WebProof：http://114.55.113.111/
- 智采：http://114.55.113.111/zhicai/
- 本次通过的 WebProof 实测：http://114.55.113.111/runs/47

两个入口及 API 均由 Nginx Basic Auth 保护。演示用户名为 `interviewer`；密码不进入版本库，服务器凭据文件为 `/opt/interview/access.txt`（仅 root 可读）。当前为 HTTP，未配置 HTTPS。

## 运行结构

- 发布目录：`/opt/interview/releases/20261001/`
- WebProof：`webproof/.venv311/bin/python`，Python 3.11.16，监听 `127.0.0.1:8010`。
- 智采：`zhicai/.venv/bin/python`，监听 `127.0.0.1:8011`。
- Nginx 监听 80，将 `/zhicai-api/` 转发至智采；智采前端构建参数为 `VITE_API_URL=/zhicai-api`、`--base=/zhicai/`。
- Mailpit 仅监听本机 SMTP 1025、HTTP 8025，用于合成演示邮件，不连接个人邮箱、不向外投递。
- 两个项目的模型配置保存在各自 `.env` 中，权限 600；配置值不进入版本库。
- systemd 配置及 Nginx 配置副本保存在 `deploy/interview/`。

## 资源与服务

`interview-webproof.service`、`interview-zhicai.service`、`interview-mailpit.service` 和 Nginx 均已启用开机启动。旧 `webqa.service` 已停止并禁用，原目录 `/opt/webqa` 保留。

WebProof 与智采归属 `interview.slice`，合计内存软阈值 800 MiB、硬上限 850 MiB、CPU 上限 140%，防止占满整机。WebProof 单服务硬上限 500 MiB；智采单服务硬上限 450 MiB。此配置面向低并发面试演示，浏览器任务建议一次运行一个。

2026-10-01 导航超时修复：合计内存软阈值由 600 MiB 调至 680 MiB，硬上限仍为 700 MiB。原软阈值在浏览器诊断时产生显著内存回收等待；同参数对照中，启动诊断到页面 load 的耗时从约 25 秒降至约 6.6 秒。`WEBPROOF_NAVIGATION_TIMEOUT_MS=60000` 将原固定 15 秒导航上限改为可配置的 60 秒；仍等待 `load`，超时仍报告错误，不将未加载页面视为成功。相关文件修改前备份位于 `/opt/interview/backups/navigation-fix-20261001/`。

修复验收：运行 53 重跑 SauceDemo「登录并将 Backpack 加入购物车」，27.89 秒通过；完成 5 个操作、7 次模型调用，购物车 URL、商品名称、购物车角标三项断言均通过。验证期间服务未自动重启，未发生 OOM，内存回收等待的 full avg10 降至 0.07%。本地及服务器 102 项后端测试均通过。

初始导航网络重试：仅 `net::ERR_TIMED_OUT`、`ERR_CONNECTION_TIMED_OUT`、`ERR_CONNECTION_RESET`、`ERR_CONNECTION_CLOSED`、`ERR_NETWORK_CHANGED` 最多尝试三次，退避 1 秒、2 秒；取消或用例时限到达时不再重试。此逻辑仅位于运行入口，不重放登录、加购、提交订单等后续动作。证书错误、DNS 错误及普通页面 load 超时不重试。每次错误记录在服务日志和运行 `metrics.navigation_errors`，实际重试次数计入 `metrics.retries`。重试后仍由原断言与独立裁决判断结果。修改前备份：`/opt/interview/backups/navigation-retry-20261001/`；本地及云端 109 项测试通过，含临时错误恢复、重试耗尽、非重试错误、取消及时间预算回归测试。

```bash
systemctl status nginx interview-webproof interview-zhicai interview-mailpit
systemctl show interview.slice -p MemoryCurrent -p MemoryMax
cat /sys/fs/cgroup/interview.slice/memory.events
journalctl -u interview-webproof -u interview-zhicai -n 100 --no-pager
```

停止本次应用以释放资源：

```bash
systemctl stop interview-webproof interview-zhicai
```

## 数据与验证

WebProof 使用原服务器数据库的 SQLite 一致性副本及原截图；没有上传本地业务数据库。智采使用仓库初始化脚本生成的 5,000 条示例订单，并通过 Mailpit 注入合成采购邮件。

已验证：

- 云端后端测试：WebProof 102 项、智采 59 项通过。
- 公网两套页面、登录挑战、API 访问保护、WebProof 历史详情和截图、智采邮件与订单列表。
- 智采中文 PDF 生成与下载。
- 充值后智采真实模型需求提取；普通申请通过合规，超预算/超容量申请被拦截；对话编排能跳转邮件视图。
- WebProof 运行 47：真实 Chromium + 模型验证 Example Domain，28.74 秒完成并判为 passed。

部署期间曾发生服务器响应严重变慢并由用户重启；没有找到明确 OOM 日志，原因未被证实。恢复后实施 cgroup 资源限制，再完成上述顺序验收；验收时未触发内存硬限额或 OOM。曾因模型余额不足返回 402，充值后已复测成功。运行 45 的中断和运行 46 的浏览器缺失错误保留为真实记录。

## 回滚

### 工作台加载反馈修复（2026-10-01）

- 修复首次请求未完成或失败时误显示零统计和空记录；增加骨架占位、4 秒慢连接提示、15 秒请求超时和手动重试。
- 轮询改为请求结束后间隔 15 秒，切换周期或离开页面时取消旧请求；后台刷新期间保留已有数据。
- nginx 开启 CSS、JavaScript（含 text/javascript）和 JSON 的 gzip 压缩。公网浏览器实测主脚本传输量约 285 KB 降至 102 KB，工作台 API 约 37 KB 降至 5.8 KB。
- 前端构建通过；本地与公网浏览器验证请求失败、手动恢复、慢请求提示及超时。未复现用户此前的长时间卡顿，不能据此保证网络延迟已消失。
- 此次仅更新前端和重载 nginx；备份位于 `/opt/interview/backups/dashboard-loading-20261001/`，其中 `frontend.tar.gz` 保存原 dist，`nginx.conf` 保存原入口配置。

原服务文件备份：`/opt/interview/backups/webqa.service.before`；原部署归档：`/opt/interview/backups/webqa-before-20261001.tar.gz`。原目录仍在，无需解压覆盖即可回滚入口：

```bash
systemctl stop interview-webproof interview-zhicai
systemctl disable interview-webproof interview-zhicai
systemctl disable --now nginx
systemctl enable --now webqa
```

回滚后智采入口停止提供服务，80 端口恢复由原 WebProof 占用。

2026-10-01 工作台接口超时恢复：两服务和浏览器同时运行时，父级 680/700 MiB 限额触发持续回收（PSI full avg10 约 95%），本机工作台接口超过 10 秒超时。在线调至 800/850 MiB 后公网工作台复测 75 ms、运行列表 52 ms，随后本机工作台 18 ms，PSI full avg10 降至 1.30%。通过 systemctl set-property 持久化；服务未重启，NRestarts=0。保留各子服务原硬上限及低并发建议。
