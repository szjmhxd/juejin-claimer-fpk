# AGENTS.md — juejin-claimer-fpk 开发约定

> 免责声明：本项目为非掘金官方第三方工具；自动签到/抽奖可能违反平台规则并带来账号风险，仅供个人学习研究，不绕过验证码，只点击每日免费抽奖、绝不点击付费抽奖。完整声明见根目录 `DISCLAIMER.md`，所有对外入口（README、fpk manifest 描述、安装向导、管理界面、CLI `--help`）必须保留免责声明提示。

## 项目定位

- fnOS 原生 fpk：`appname=juejin-claimer`、`platform=all`、`ctl_stop=true`、`config/privilege` run-as root、`desktop_uidir=ui`、`desktop_applaunchname=juejin-claimer.main`。manifest 不写 `service_port` / `checkport`。
- 不依赖 Docker、不打包浏览器；核心在 `vendor/app/juejin-claimer.py`（纯 Python 3 标准库），仅通过 `127.0.0.1:16002`（fygo-browser CDP 网关）驱动飞牛「Chrome 浏览器」。
- 目标重点是**签到后的每日一次免费抽奖**，不是签到本身：已签到也照常进入抽奖页检查并领取免费抽奖；签到仅在今日未签时补签。

## 抽奖安全规则（绝对不可放宽）

- `choose_draw_target(lottery)` 只返回 `action="draw"` 当且仅当存在可见、`hasFree=true` 且 `paid=false` 的项；`freeCount==0`、`alreadyDrawnHint` 或只剩 `paid` 项时返回 `already` 不点击；`freeCount>0` 但找不到明确免费按钮时返回 `none`，**不得回退为盲点 `#turntable-item-0` / `.turntable` 等候选**。修改选择器或判定时必须在 `tests/test_juejin_claimer.py` 保持覆盖「绝不点 200 矿石付费抽奖」的测试。
- 页面出现 `accessError` 或 `captchaHint`（访问异常 / 安全验证 / 验证码 / 拖动滑块）时，`classify_probe` 优先判 `security_check`，`run_once` 立即中断并按 `login_lost` 通知；不破解、不绕过、不自动提交验证码。
- 中奖结果以页面内 fetch/XHR 钩子捕获的 `lottery/(draw|ten_draw)` 响应为准：解析 `err_no==0` 与 `lottery_name`（或 `prize_name` / `LotteryBases`）；解析失败才用中奖弹窗文案兜底。中奖后尝试点击「收下奖励 / 收下 / 开心收下 / 领取奖励」。
- 抽奖页免费次数优先读页面文案「免费(抽奖)?次数 N」，读不到时用页面内同源 `fetch` 调 `API_LOTTERY_CONFIG` 兜底。

## 核心脚本约定（`vendor/app/juejin-claimer.py`）

- 关键常量：`SIGNIN_URL=https://juejin.cn/user/center/signin?from=main_page`、`LOTTERY_URL=https://juejin.cn/user/center/lottery?from=sign_in_success`、`HOME_URL=https://juejin.cn`；页面选择器集中在 `JS_PROBE` / `JS_FIND_SIGN` / `JS_LOTTERY_STATE` / `JS_PREPARE_TARGET` / `JS_INSTALL_HOOK` / `JS_MODAL_INFO` / `JS_FIND_CLAIM_BTN`，页面改版时优先改这些 JS 常量并更新单测样例。
- `DEFAULTS` 见脚本顶部：`RUN_TIMES`、`RUN_JITTER_MIN`、`RETRY_COOLDOWN_MIN`、`MAX_RETRIES`、`WEBHOOK_URL`、`WEBHOOK_SPECIAL_URL`、`NOTIFY_*`、`NOTIFY_COOLDOWN_HOURS`、`HEARTBEAT_*`、`WEBHOOK_TIMEOUT`、`LOG_ROTATE_HOURS`、`LOG_KEEP_FILES`、`JOURNAL_RETENTION_DAYS`、`DRY_RUN`、`WEB_*`、`KEEP_LAST_RUNS`。
- 通知事件：`run_success` / `run_failed` / `login_lost` / `unreachable` / `heartbeat` / `test`。`WEBHOOK_URL` 为统一渠道；`WEBHOOK_SPECIAL_URL` 仅用于 `login_lost` / `unreachable`。推送 JSON 保留 `source="juejin-claimer"`、`app`、`event`、`level`、`message`、`time`、`host`；`_finish_result` 另给运行类通知补 `run_id` / `journal_id`，成功带 `prize`/`signed`/`signed_now`/`lottery_done`/`already_drawn`/`ore`，失败带 `reason`，登录丢失带 `login_state`/`reason`/`hint`，无法访问带 `kind`/`title`/`detail`；`mask_secret()` 脱敏 Webhook Token，日志与接口不回显明文。
- 调度：`normalize_run_times` 解析并排序最多 12 个 `HH:MM`；`_jitter_seconds` 把每个日期+时刻的随机延迟写入 `state.schedule.jitter` 保持稳定；`upcoming_runs` 返回含延迟的计划；定时失败按 `RETRY_COOLDOWN_MIN` / `MAX_RETRIES` 重试，登录丢失与手动触发不自动重试。
- 日志/轨迹：`Logger` 写 `logs/claimer.log`，超过 2MB 或 `LOG_ROTATE_HOURS` 到期由 `rotate_log_file()` 归档到 `logs/archive/claimer-*.log` 并按 `LOG_KEEP_FILES` 清理；`Journal` 写 `journal/<run_id>/journal.json` + `step-NN.png`，`run_once` 每步记录动作/消息/页面 URL/点击坐标与按钮文字/截图；`prune_journals` 按 `JOURNAL_RETENTION_DAYS` 与最多 30 次清理并跳过 running。
- Cookie 导入：`import_cookies` 只接受 `juejin.cn` 及其子域 Cookie、最多 300 个；经 CDP `Network.setCookie` 写入后探测登录态；绝不落盘/写日志/回显 Cookie 值。对应导出脚本 `scripts/export_juejin_cookies.py`（仅 Windows，DPAPI/AES 解密 Ego/Edge/Chrome 或 `--cdp --fresh-profile` 临时窗口，只导出 `juejin.cn`）。
- CLI：`--daemon`（定时 + 统一网关界面）、`--web --web-port`（本地预览，仅 TCP）、`--run-once [--dry-run]`、`--probe`、`--test-webhook`、`--heartbeat`、`--data-dir`、`--version`、`--help`。

## Web 管理界面（`vendor/app/juejin_claimer_web.py` + `vendor/app/ui/`）

- 同进程 `start_servers`；默认**只监听**飞牛统一网关的 unix socket：`target/app.sock` 与 `var/app.sock`（`WEB_SOCKETS` 可覆盖），兼容前缀 `/app/juejin-claimer`；`cmd/main` 导出 `JUEJIN_BASE_PATH="/app/juejin-claimer"`，HTML 注入 `<base href="{网关前缀}/">`，CSP `base-uri 'self'`；仅 `--web` 本地预览或显式 `WEB_TCP=1` 才监听 TCP。不要加 `trim-web-app.js` 宿主凭证 SDK，也不要加应用访问令牌。
- 定时任务在 `daemon_loop` 中必须使用 `due_scheduled_run(cfg, state, now=now_local())` 判断已到点计划（含随机延迟、按 `state.schedule.last_triggered_key` 只触发一次），不要改回只返回未来计划的 `next_scheduled_run()` 做触发判断。`fpk/cmd/main` 启动守护进程时 stdout 必须丢弃（Logger 已写 claimer.log 并 print，重定向到同一文件会让日志每行重复）。
- 前端原生 HTML/CSS/JS（无外链、CSP 禁内联脚本与内联样式）；五页 `today / history / logs / notify / settings`，支持 hash `#logs/raw`、`#logs/journal` 与 `hashchange` 切换。工具栏「独立页面打开」通过 `<base>` 计算当前飞牛网关地址 `base.origin + base.pathname + 当前 hash`，以 `target=_blank` 在新标签页复用飞牛登录态。改动前端前遵循用户本机 `apple-design-skill`（`C:\Users\szjm\.agents\skills\apple-design`），先读 `SKILL.md` 与对应 `references/`。
- 日志页为左侧筛选列表 + 右侧详情的 `.logs-workbench`；窄屏（<900px）先列表，点击后进详情并可返回。纯日志与归档统一 `.log-terminal-wrap` + `pre.log-terminal`，固定深色配色（`#0F1B2D` 背景、`#ECECEC` 正文、`#A9B8CC` 次要文字、`#22314A` 边框），不随浅/深主题变化。每一步截图日志用 `dialog#shot-viewer` 原生模态在页内放大，支持上一张/下一张、Esc、遮罩关闭。
- 「通知」为独立一级页（`renderNotify` / `loadNotify`），集中 Webhook 统一/特殊渠道、事件开关、冷却与心跳、测试通知与 `/api/notifications` 最近记录，不再在设置页重复表单；设置保存仍走 `POST /api/settings`（只提交通知字段）。设置页 `renderSettings` 生成五分类（`schedule` / `login` / `logs` / `agent` / `disclaimer`）；`disclaimer` 只读、`login` 与 `agent` 隐藏保存栏；`agent` 面板由 `agentPanelHtml()` 渲染并随 `renderSettings()` 重建，注意 `hidden` 属性必须按 `state.settingsCat` 计算，否则保存/刷新后会空白。窄屏先分类列表再详情并可返回。保存设置成功后重新拉取 overview；在设置页调用 `loadOverview` 时需同步刷新设置面板。
- 进入页面自动探测 CDP 网关与掘金登录态并展示状态、错误摘要与「去导入登录态」入口；管理页面 API 接口：`GET /api/health`、`GET /api/overview`、`GET /api/history`、`GET /api/notifications`、`GET /api/logs`、`POST /api/logs/rotate`、`GET /api/logs/download`、`GET /api/logs/archive`、`GET /api/journal/runs`（返回 `items`）、`GET /api/journal/run?id=<run_id>`（返回 `run`）、`GET /api/journal/file?run=<run_id>&name=`、`GET/POST /api/settings`、`GET/POST /api/agent-keys`、`POST /api/agent-keys/revoke`、`POST /api/actions/run-now`、`POST /api/actions/test-webhook`、`POST /api/actions/heartbeat`、`POST /api/login/check`、`POST /api/session/import`；`/api/journal/file` 只允许 png/jpg/jpeg/json 且防路径穿越。
- Agent 调试 API 在独立模块 `vendor/app/juejin_agent_api.py`：Key 前缀 `jjk_`，只存 SHA-256 到 `<data>/agent_keys.json`，明文只在创建响应出现一次；有效期 1–1440 分钟，默认 60，支持吊销；仅存在有效 Key 时监听独立 TCP 端口（默认 `0.0.0.0:8641`，环境变量 `AGENT_API_HOST` / `AGENT_API_PORT` 覆盖），吊销最后一个有效 Key 后自动停止监听，不影响统一网关 unix socket。所有 `/api/agent/*`（除 `/health`）需 `Authorization: Bearer` 或 `X-API-Key`；读权限 `read`、触发权限 `run`，不提供通过 Agent API 管理 Key 的接口；日志只记 Key 用途名称，不记录明文。
- 免责声明全覆盖：页面底部常驻 `.app-disclaimer`、侧栏底部 `.sidebar-disclaimer`、设置页「免责声明」只读分类、安装向导、manifest 的 `desc`/`changelog`、CLI `--help` epilog。修改免责声明文案时同步更新这些位置。

## 打包与仓库约定

- `scripts/build-fpk.mjs`：零依赖打包器；会把 `vendor/app/`、`fpk/ui/`（含 `ui/config` 与 `icon_*.png`）、`fpk/config/` 打进 `app.tgz`（解压后 `target/ui/config` 才能被 fnOS 识别「打开」按钮与桌面图标）；外层放 `manifest`（自动写入 `app.tgz` md5 的 `checksum`）、`cmd/`、`config/`、`wizard/`、`ICON.PNG`/`ICON_256.PNG`。打包前自动检查 CRLF（必须 LF）、`node --check app.js`、Python 语法与 JSON 配置有效性。产物在 `dist/`，不入库。
- 图标由 `scripts/make_icon.py`（Pillow）生成到 `fpk/ui/images/icon_256.png`、`icon_64.png` 与 `fpk/ICON_256.PNG`、`ICON.PNG`。
- `fpk/cmd/*`、`fpk/wizard/*`、`vendor/app` 全部文本文件必须 LF；`.gitattributes` 统一 `* text=auto eol=lf`，图片/fpk/tgz 标 binary。
- 不记录、不输出任何凭据：Webhook Token 仅允许经 `mask_secret()` 脱敏后出现；不打印 Cookie；界面接口不回显明文 Token。`juejin-cookies*.json`、`cookies*.json` 已在 `.gitignore`。
- 提交信息使用 Conventional Commits（feat/fix/docs/refactor/test/chore）并中文简述；每个独立改动单独 commit；提交前 `python -m unittest tests.test_juejin_claimer -v`、`node --check vendor/app/ui/app.js`、`node scripts/build-fpk.mjs`。不提交 `dist/`、`data/`、`vendor/app/data/`。
- 若更新了本应用的通知机制/事件字段，同步更新 `E:\learn\飞牛\notification-archive`（GitHub 私有 `szjmhxd/fnos-notification-archive`）对应文档并提交推送，只写机制与字段名，不写真实密钥、邮箱或内网 IP。

## 常用命令

```bash
# 单测
python -m unittest tests.test_juejin_claimer -v
# CDP 集成测试（本机 Chrome headless + 本地 mock 掘金页面，不访问真实站点）
python -m unittest tests.test_cdp_integration -v

# 本地预览 + 演示数据
python tests/make_demo_data.py "$TEMP/juejin-claimer-demo"
python vendor/app/juejin-claimer.py --web --web-port 39394 --data-dir "$TEMP/juejin-claimer-demo"
# 打开 http://127.0.0.1:39394/#today

# 打包
node scripts/build-fpk.mjs
```

## 已知限制

- 选择器基于 2026-12 掘金签到页与幸运抽奖页结构及公开脚本做法编写；真实页面若改版（按钮文案、DOM class、接口字段变化），需以飞牛 Chrome 实际页面与轨迹截图为准调整 JS 常量并补测试。
- 未在真实 NAS 上完成真机签到/抽奖验证；首次部署请先开启试运行模式并观察日志与截图轨迹。
- 登录态依赖飞牛 Chrome 浏览器中已登录的掘金会话；若登录过期，应用会发送登录丢失通知并提示重新登录或导入 Cookie。