# juejin-claimer — 掘金签到与每日免费抽奖（飞牛 fnOS 原生 fpk）

> **免责声明（请先阅读）**：本应用是个人开发的**非掘金官方第三方工具**，与稀土掘金（juejin.cn）无任何隶属、合作、授权或背书关系。自动签到与自动抽奖可能违反掘金平台规则，存在账号被限制、暂停、封禁或奖励失效等风险；本应用仅供个人学习与技术研究，**不会破解、绕过或自动提交验证码 / 人机校验**，**只点击每日免费抽奖、绝不点击 200 矿石等付费抽奖**。请自行查阅并遵守掘金最新规则，自行评估风险并优先在掘金 App / 网页手动签到与抽奖；如不同意或无法接受风险，请停止安装与使用。完整条款见 [DISCLAIMER.md](DISCLAIMER.md)。

`juejin-claimer` 是参考 `epic-claimer-fpk` 形态实现的飞牛 fnOS 原生应用包：**不依赖 Docker、不内置浏览器、纯 Python 3 标准库**，通过 CDP 复用飞牛应用中心「Chrome 浏览器」（fygo-browser）里已登录的掘金会话，每天完成掘金签到，并在签到后进入「幸运抽奖」页，**只领取每日一次的免费抽奖**。

## 核心重点：签到后的免费抽奖

签到只是前菜，本应用真正关心的是**签到后每天第一次免费抽奖**。网上常见的油猴脚本（例如直接用 iframe 定时跳转并盲点 `#turntable-item-0`）会在页面未加载完、弹窗未关闭、免费次数已用完时误点或假成功；本应用参考了以下较可靠的做法后重写：

- 抽奖前读取幸运抽奖页的**免费次数**（页面文案「免费抽奖次数：N」+ 页面内接口 `lottery_config/get` 兜底）。
- 查找抽奖项时同时检查**免费标记**（`div.text.text-free` 等 `*free*` 元素或按钮文字含「免费」），且**不含**「单抽 200 / 200 矿石 / 十连」等付费字样。
- 只有确认带免费标记才点击；免费次数为 0、页面提示今日已抽，或只剩「单抽 200 矿石 / 十连」时直接判定今日已抽，**不点击任何付费按钮**。
- 页面显示还有免费次数但找不到明确的免费按钮时，本轮判失败并记录原因，**宁可失败也不盲点**。
- 点击前在页面注入 fetch / XHR 钩子，点击后从 `lottery/draw`（或 `ten_draw`）响应中解析 `err_no` 与 `lottery_name` 确认中奖结果，再尝试点击「收下奖励 / 收下 / 开心收下 / 领取奖励」。
- 遇到「访问异常 / 安全验证 / 验证码 / 拖动滑块」立即中断本轮并发送登录丢失通知，不绕过验证码。

## 功能特性

- **原生 fnOS fpk**：`appname=juejin-claimer`、`platform=all`、`run-as: root`，桌面图标 + 飞牛统一网关（Unix Socket，不监听页面 TCP 端口、不需要访问令牌/密码）。
- **Apple 风格管理界面**：五页「今日 / 历史 / 日志 / 通知 / 设置」，跟随系统深浅色，窄屏自适应；工具栏始终提供「独立页面打开」按钮，可在新标签页打开当前飞牛统一网关地址（`/app/juejin-claimer/` + 当前页 hash），自动复用飞牛登录态，无需端口或访问令牌。
  - **今日**：今日签到与免费抽奖结果、奖品与矿石变化、下次自动运行时间、登录态卡片、立即执行 / 立即签到并抽奖 / 查看运行轨迹。
  - **历史**：运行记录列表（全部 / 成功 / 失败 / 无法访问），显示签到、抽奖、奖品与摘要，可跳转查看每次运行的步骤轨迹。
  - **日志**：左侧筛选列表 + 右侧详情，分为：
    - **纯日志**：固定深色终端（背景 `#0F1B2D`、正文 `#ECECEC`、次要文字 `#A9B8CC`），每 2 秒自动刷新、可暂停、立即刷新、立即切割、下载当前日志、查看历史归档原文。
    - **每一步截图日志**：按运行记录筛选，展示每一步动作、说明、点击坐标与按钮文案、页面 URL、截图缩略图；点击截图在本页弹层放大并支持上一张 / 下一张。
  - **通知**：独立配置页，集中管理 Webhook 统一渠道 / 特殊渠道 URL、七项事件与心跳开关、告警冷却与心跳间隔、保存按钮、六种测试通知（通用 / 成功 / 失败 / 登录丢失 / 无法访问 / 心跳）以及最近通知记录（发送状态、渠道、失败原因与消息摘要，最多展示最近 60 条）。
  - **设置**：五分类菜单（定时任务 / 登录态导入 / 日志与轨迹 / Agent API 高权限密钥 / 免责声明），切换分类保留未保存修改；可在线保存定时与日志设置、导入 Cookie JSON、探测登录态、切割日志、生成 / 吊销 Agent API 临时 Key。
- **运行轨迹与截图**：每次运行写入 `journal/<run_id>/journal.json` 与 `step-NN.png`，记录打开签到页、检查登录与签到状态、点击签到、进入抽奖页、判定免费抽奖、点击免费抽奖、抽奖结果、收下奖励等步骤；默认保留最近 30 次 / `JOURNAL_RETENTION_DAYS` 天。
- **日志切割**：默认每 24 小时或单文件超过 2MB 自动归档到 `logs/archive/claimer-YYYYMMDD-HHMMSS.log`，保留最近 14 份。
- **登录态探测与导入**：进入页面可自动探测 CDP 网关与掘金登录态；若飞牛 Chrome 里难以完成登录，可用 `scripts/export_juejin_cookies.py` 从本机 Edge / Chrome / Ego 导出 `juejin.cn` Cookie（支持 `--cdp --fresh-profile` 临时窗口登录），在「设置 → 登录态导入」选择 JSON 导入。Cookie 只经 CDP 写入飞牛 Chrome 浏览器，不保存到应用数据目录，不写日志、不回显。
- **Webhook Hub 通知**：独立「通知」页统一配置；四类事件各自独立开关，支持统一渠道 + 登录丢失 / 无法访问特殊渠道，另有定时心跳；推送内容为中文摘要并带事件字段，便于 Webhook Hub 路由，并在页面展示最近通知发送记录。
- **定时任务**：默认每天 `08:30`（可配置多个 `HH:MM`，最多 12 个）执行，每个时刻有 0–`RUN_JITTER_MIN` 分钟稳定随机延迟；失败后按 `RETRY_COOLDOWN_MIN` 重试，每天最多 `MAX_RETRIES` 次；登录丢失与手动运行不自动重试。
- **试运行模式**：开启 `DRY_RUN`（设置 → 定时任务）后只检查登录、签到状态与免费次数，不点击签到/抽奖，适合首次在 NAS 上确认选择器与登录态是否正常。

## 安装

1. 下载 release 中的 `juejin-claimer_1.1.1_all.fpk`（或运行 `node scripts/build-fpk.mjs --version 1.1.1` 自行打包）。
2. 飞牛 fnOS → 应用中心 → 手动安装 → 选择 `.fpk` 文件。安装向导会先展示免责声明与使用说明。
3. 在飞牛应用中心「Chrome 浏览器」（fygo-browser）窗口中打开 `https://juejin.cn` 并登录账号，保持至少一个标签页不关闭。
4. 从飞牛桌面点击「掘金签到抽奖」图标打开管理界面；在「设置 → 登录态导入」点「重新检测登录态」确认已登录。若使用试运行模式，可先点「立即执行」验证页面与免费次数读取。
5. 在「通知」页粘贴 Webhook Hub 会话接收 URL（可选特殊渠道），保存后在「测试通知」卡片点击「通用测试」确认可达；需要让 Agent 调试时可到「设置 → Agent API 高权限密钥」生成临时 Key。

> 首次使用建议先开启**试运行模式**并点一次「立即执行」，在「日志 → 纯日志 / 每一步截图日志」确认签到页与抽奖页正常识别后，再关闭试运行模式让定时任务真正签到抽奖。掘金页面可能改版，如果识别不到按钮或免费标记，请先查看轨迹截图与日志里的控件摘要。

## Webhook Hub 通知

在「通知」页填写：

- **统一渠道 `WEBHOOK_URL`**：接收成功 / 失败 / 登录丢失 / 无法访问（各自开关）。
- **特殊渠道 `WEBHOOK_SPECIAL_URL`**（可选）：只接收登录丢失 / 无法访问两类紧急事件。

推送 JSON 主要字段：`source: "juejin-claimer"`、`app`、`event`（`run_success` / `run_failed` / `login_lost` / `unreachable` / `heartbeat` / `test`）、`level`、`message`、`time`、`host`、`run_id` / `journal_id`（每次运行附带）；成功事件另带 `prize`、`signed`、`signed_now`、`lottery_done`、`already_drawn`、`ore`，失败事件另带 `reason`，登录丢失另带 `login_state` / `reason` / `hint`，无法访问另带 `kind` / `title` / `detail`。建议在 Webhook Hub 里按 `event` 字段路由或按 `source` 过滤。

> 通知 URL 中的 Token 属于凭据，只会在设置接口中脱敏显示，不会回显明文；界面中显示为 `http://host/hook/juejin-claimer/***`。

## Agent API 高权限临时 Key（调试用）

在「设置 → Agent API 高权限密钥」生成用途明确、带有效期的临时 Key：

- 明文以 `jjk_` 开头，**只在生成时显示一次**，服务端只在 `<数据目录>/agent_keys.json` 保存 SHA-256 摘要；有效期 1–1440 分钟（默认 60），可随时吊销，到期或吊销后返回 401。
- 管理页面本身仍只走飞牛统一网关 Unix Socket；**只有存在有效 Key 时**才额外监听独立 TCP 端口（默认 `0.0.0.0:8641`，可用 `AGENT_API_HOST` / `AGENT_API_PORT` 覆盖），吊销最后一个有效 Key 后自动停止监听。
- 请求头使用 `Authorization: Bearer jjk_...` 或 `X-API-Key: jjk_...`；权限范围 `read` + `run`，高权限但不能通过 Agent API 管理其他 Key。
- 只读接口：`GET /api/agent/health`（无需 Key）、`/me`、`/status`、`/overview`、`/history?limit=50`、`/journal/runs?limit=10`、`/journal/latest`、`/journal/run?id=`、`/journal/file?run=&name=`、`/logs?lines=200`、`/logs/archive?name=`、`/notifications`、`/settings`（脱敏）。
- 触发接口（POST）：`/api/agent/actions/run-now`（JSON `{"dry_run": false}`）、`/login-check`、`/test-webhook`（JSON `{"event": "test"}`）、`/heartbeat`、`/rotate-logs`。

```bash
BASE="http://<NAS-IP>:8641/api/agent"
curl -H "Authorization: Bearer jjk_..." "$BASE/status"
curl -H "Authorization: Bearer jjk_..." "$BASE/journal/latest"
curl -X POST -H "Authorization: Bearer jjk_..." -H "Content-Type: application/json" \
  -d '{"dry_run": true}' "$BASE/actions/run-now"
```

> 从 NAS 以外的设备访问时，请确认飞牛防火墙 / Docker 网络允许该端口；如只想本机或 Tailscale 访问，可把 `AGENT_API_HOST` 设为对应网卡地址。调用日志只记录 Key 用途名称，不记录明文 Key。

## 日志与数据目录

应用数据目录为 `/var/apps/juejin-claimer/var/`（本地预览时可用 `--data-dir` 指定）：

| 路径 | 说明 |
| --- | --- |
| `juejin-claimer.env` | 配置文件（键值对，权限 600） |
| `state.json` | 运行状态、最近一次结果、历史记录、通知记录、登录态、调度随机延迟 |
| `logs/claimer.log` | 当前运行日志 |
| `logs/archive/claimer-*.log` | 切割归档日志 |
| `logs/lifecycle.log` | fpk 生命周期日志（安装/升级/启动/停止） |
| `journal/<run_id>/journal.json` | 某次运行的步骤轨迹（动作、坐标、按钮文字、URL、截图索引） |
| `journal/<run_id>/step-NN.png` | 该次运行的逐步截图 |
| `agent_keys.json` | Agent API 临时 Key 记录（只存 SHA-256 摘要与元数据，不存明文） |

## 配置项（`juejin-claimer.env`）

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `CDP_BASE` | `http://127.0.0.1:16002` | 飞牛「Chrome 浏览器」CDP 网关（只监听回环） |
| `RUN_TIMES` | `08:30` | 每日定时时刻，逗号分隔，最多 12 个 |
| `RUN_JITTER_MIN` | `20` | 每个时刻额外随机延迟上限（分钟），同一天的延迟保持稳定 |
| `RETRY_COOLDOWN_MIN` | `30` | 失败后重试间隔（分钟） |
| `MAX_RETRIES` | `2` | 每天定时任务最多自动重试次数（0 表示不重试） |
| `WEBHOOK_URL` / `WEBHOOK_SPECIAL_URL` | 空 | Webhook Hub 统一渠道 / 特殊渠道接收 URL |
| `NOTIFY_SUCCESS` / `NOTIFY_FAILURE` | `1` / `1` | 成功 / 失败通知开关 |
| `NOTIFY_LOGIN_LOST` / `NOTIFY_UNREACHABLE` | `1` / `1` | 登录丢失 / 无法访问通知开关 |
| `NOTIFY_SPECIAL_LOGIN_LOST` / `NOTIFY_SPECIAL_UNREACHABLE` | `1` / `1` | 是否向特殊渠道发送登录丢失 / 无法访问 |
| `NOTIFY_COOLDOWN_HOURS` | `6` | 同一失败原因的 Webhook 通知冷却（小时） |
| `HEARTBEAT_ENABLED` / `HEARTBEAT_INTERVAL_MIN` | `1` / `30` | 定时心跳开关与间隔（分钟） |
| `WEBHOOK_TIMEOUT` | `10` | Webhook 请求超时（秒） |
| `LOG_ROTATE_HOURS` | `24` | 日志定时切割周期（小时），单文件超过 2MB 也会切割 |
| `LOG_KEEP_FILES` | `14` | 历史归档保留份数 |
| `AGENT_API_HOST` / `AGENT_API_PORT` | `0.0.0.0` / `8641` | Agent 调试 API 监听地址与端口（仅在生成有效 Key 后监听） |
| `JOURNAL_RETENTION_DAYS` | `30` | 步骤轨迹保留天数（最多同时保留 30 次） |
| `DRY_RUN` | `0` | 置 1 时只检查状态，不点击签到/抽奖 |
| `WEB_TCP` / `WEB_HOST` / `WEB_PORT` | `0` / `127.0.0.1` / `39394` | 仅本地预览使用；NAS 上默认只走统一网关 Unix Socket |

## 命令行

在应用目录（或本地项目 `vendor/app`）执行：

```bash
python3 juejin-claimer.py --help
python3 juejin-claimer.py --version
python3 juejin-claimer.py --probe                # 只探测 CDP 与掘金登录态
python3 juejin-claimer.py --run-once --dry-run   # 只检查登录/签到/免费次数，不点击
python3 juejin-claimer.py --run-once             # 立即执行一次签到 + 免费抽奖
python3 juejin-claimer.py --web --web-port 39394 # 本地预览管理界面（不运行定时任务）
python3 juejin-claimer.py --daemon               # 守护进程（定时任务 + 统一网关界面）
python3 juejin-claimer.py --test-webhook         # 发送测试 Webhook 通知
python3 juejin-claimer.py --heartbeat            # 立即发送一次心跳
```

本地预览可用 `--data-dir <临时目录>` 指定演示数据目录，配合 `python tests/make_demo_data.py <目录>` 生成演示状态、日志与轨迹截图。

## 从本机浏览器导入掘金 Cookie（可选）

如果飞牛 Chrome 浏览器里扫码/验证登录不方便，可先在本机已登录掘金的浏览器上导出：

```bash
# 推荐：打开独立临时窗口登录掘金，不影响现有浏览器窗口，自动检测登录后导出
python scripts/export_juejin_cookies.py --browser edge --cdp --fresh-profile --output juejin-cookies.json

# 或关闭浏览器后读取本地 Cookie 数据库（新版 Chrome/Edge 为 v20 App-Bound 加密时请改用上面的 --cdp）
python scripts/export_juejin_cookies.py --browser chrome --output juejin-cookies.json
```

脚本只导出 `juejin.cn` 域名 Cookie，不打印 Cookie 值；生成的 `juejin-cookies.json` 含登录凭据，导入后请删除，切勿提交到 git 或发给他人。管理界面「设置 → 登录态导入」选择该文件导入，后端会经 CDP 清理旧 Cookie、写入新 Cookie 并验证登录态。

## 开发与打包

依赖：Python 3.9+（仅运行核心与 Web 服务，纯标准库）、Node.js 22+（打包脚本）、Pillow（仅 `scripts/make_icon.py` 重新生成图标用）。

```bash
# 单元测试
python -m unittest tests.test_juejin_claimer -v

# CDP 集成测试（本机 Chrome headless + 本地 mock 掘金页面，不访问真实站点；未找到 Chrome 时自动跳过）
python -m unittest tests.test_cdp_integration -v

# 语法检查
python -m py_compile vendor/app/juejin-claimer.py vendor/app/juejin_claimer_web.py vendor/app/juejin_agent_api.py
node --check vendor/app/ui/app.js

# 打包（自动检查 LF、Python/JS 语法与 JSON 配置）
node scripts/build-fpk.mjs
# 产物：dist/juejin-claimer_1.1.1_all.fpk
```

参考工程：`epic-claimer-fpk`（统一网关 Web 界面、日志/轨迹、Cookie 导入与 fpk 打包结构）。前端设计遵循本机 `apple-design-skill` 语义令牌；日志终端固定深色配色为用户长期偏好。

## 代码参考声明

抽奖判定与页面选择器思路参考了以下公开项目，代码为本项目独立重写（纯 Python 标准库 + 原生前端）：

- [`tomoyachen/juejin-signin`](https://github.com/tomoyachen/juejin-signin)：抽奖前要求 `#turntable-item-0` 存在且 `div.text.text-free` 存在才点击，并等待中奖弹窗。
- [`Se7eni/juejin-signin`](https://github.com/Se7eni/juejin-signin)：Chrome + CDP 真实页面自动化、按文字查找签到/抽奖入口、监听 Network 抓 `lottery/draw` 响应确认 `err_no=0` 与奖品名。
- 掘金社区公开页面结构（签到页 `button.signin` / `button.signedin`、幸运抽奖页 `.turntable-item` / `.text-free` 等）。

本项目与上述作者无关联；如相关项目作者认为引用不当，请通过仓库 issue 联系调整。

## 许可证

[MIT](LICENSE)（仅覆盖本项目代码；第三方平台、页面与商标归其权利人所有）。