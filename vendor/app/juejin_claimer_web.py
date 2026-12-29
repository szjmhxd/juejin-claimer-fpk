#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
juejin-claimer 内嵌 Web 管理界面（纯 Python 标准库 http.server）。

- 与守护进程同进程运行（daemon_loop 里 start_servers）；也可用 `juejin-claimer.py --web` 本地预览。
- 默认只监听飞牛统一网关的 unix socket（${TRIM_APPDEST}/app.sock、${TRIM_PKGVAR}/app.sock，可用 WEB_SOCKETS 覆盖），
  不占用任何 TCP 端口；仅 WEB_TCP=1 或 --web 预览时才监听 TCP。
- 支持反向代理前缀 /app/juejin-claimer：HTML 注入 <base href="<前缀>/"> 保证相对路径正确。
- 接口只做：查看状态/历史/通知/日志/轨迹、排队立即执行、探测登录态、导入掘金 Cookie（只经 CDP 写入，不落盘）、
  保存白名单设置、发送测试通知。
"""

import atexit
import json
import os
import socket
import socketserver
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer, HTTPServer
from socketserver import ThreadingMixIn
try:
    from socketserver import UnixStreamServer
except ImportError:  # pragma: no cover
    UnixStreamServer = None
from urllib.parse import parse_qs, quote, urlparse

import juejin_agent_api

DEFAULT_WEB_PORT = 39394
MAX_BODY_BYTES = 256 * 1024
PREFIXES = ("/app/juejin-claimer",)
STATIC_TYPES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
TESTABLE_EVENTS = ("test", "run_success", "run_failed", "login_lost", "unreachable", "heartbeat")
BOOL_FIELDS = (
    ("notify_success", "NOTIFY_SUCCESS"),
    ("notify_failure", "NOTIFY_FAILURE"),
    ("notify_login_lost", "NOTIFY_LOGIN_LOST"),
    ("notify_unreachable", "NOTIFY_UNREACHABLE"),
    ("notify_special_login_lost", "NOTIFY_SPECIAL_LOGIN_LOST"),
    ("notify_special_unreachable", "NOTIFY_SPECIAL_UNREACHABLE"),
    ("heartbeat_enabled", "HEARTBEAT_ENABLED"),
    ("dry_run", "DRY_RUN"),
)
INT_FIELDS = (
    ("run_jitter_min", "RUN_JITTER_MIN", 0, 120, "随机延迟分钟"),
    ("retry_cooldown_min", "RETRY_COOLDOWN_MIN", 5, 720, "失败重试间隔分钟"),
    ("max_retries", "MAX_RETRIES", 0, 5, "自动重试次数"),
    ("notify_cooldown_hours", "NOTIFY_COOLDOWN_HOURS", 0, 72, "通知冷却小时"),
    ("heartbeat_interval_min", "HEARTBEAT_INTERVAL_MIN", 1, 1440, "心跳间隔分钟"),
    ("log_rotate_hours", "LOG_ROTATE_HOURS", 1, 168, "日志切割小时"),
    ("log_keep_files", "LOG_KEEP_FILES", 1, 100, "日志保留份数"),
    ("journal_retention_days", "JOURNAL_RETENTION_DAYS", 0, 365, "轨迹保留天数"),
)


def web_dir(app):
    return os.path.join(os.path.dirname(os.path.abspath(app.__file__)), "ui")


def gateway_base_path(request_path=""):
    env = (os.environ.get("JUEJIN_BASE_PATH") or os.environ.get("WEB_BASE_PATH") or "").strip()
    if env.startswith("/") and env.strip("/"):
        return "/" + env.strip("/")
    for prefix in PREFIXES:
        if request_path == prefix or request_path.startswith(prefix + "/"):
            return prefix
    return ""


def _base_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v or "").strip().lower() in ("1", "true", "yes", "on", "是")


class WebContext:
    def __init__(self, app, cfg, log, runner=None):
        self.app = app
        self.cfg = cfg
        self.log = log
        self.runner = runner
        self.data_dir = getattr(app, "DATA_DIR", None) or app.resolve_data_dir()
        self.agent_store = None
        self.agent_server = None

    def _state(self):
        st = getattr(self.runner, "state", None) if self.runner is not None else None
        if st is not None:
            return st
        st = self.app.State(self.app.state_file_path(self.data_dir))
        st.load()
        return st

    # ---- 概览 / 历史 / 通知 ----
    def api_health(self):
        return {"ok": True, "app": self.app.APP_NAME, "version": self.app.APP_VERSION}

    def api_overview(self):
        app = self.app
        now_ts = time.time()
        state = self._state()
        last = state.data.get("last_run") or {}
        today = last if str(last.get("time") or "").startswith(app.now_local().strftime("%Y-%m-%d")) else None
        try:
            upcoming = app.upcoming_runs(self.cfg, state, count=5)
        except Exception:  # noqa: BLE001
            upcoming = []
        retry = state.data.get("retry") or {}
        notifs = state.data.get("notifications") or []
        times, _ = app.normalize_run_times(self.cfg.get("RUN_TIMES") or app.DEFAULTS["RUN_TIMES"])
        return {
            "ok": True,
            "app": app.APP_NAME,
            "version": app.APP_VERSION,
            "title": app.APP_TITLE,
            "now": app.iso_local(),
            "now_ts": now_ts,
            "today_date": app.now_local().strftime("%Y-%m-%d"),
            "runner": self.runner.status() if self.runner else "preview",
            "schedule": {
                "run_times": times,
                "jitter_min": self.cfg.int("RUN_JITTER_MIN", 20),
                "next_run": upcoming[0] if upcoming else None,
                "upcoming": upcoming,
                "retry": ({"at": retry.get("at"), "text": app.iso_local(retry.get("at")), "attempt": retry.get("attempt") or 0} if retry else None),
                "max_retries": self.cfg.int("MAX_RETRIES", 2),
                "retry_cooldown_min": self.cfg.int("RETRY_COOLDOWN_MIN", 30),
            },
            "today": today,
            "last_run": last,
            "login": app.mask_login_view(state.data.get("login") or {}),
            "last_notification": (notifs[0] if notifs else None),
            "history_count": len(state.data.get("history") or []),
            "heartbeat": state.data.get("heartbeat") or {},
            "webhook_configured": bool((self.cfg.get("WEBHOOK_URL") or "").strip()),
            "webhook_special_configured": bool((self.cfg.get("WEBHOOK_SPECIAL_URL") or "").strip()),
            "cdp_base": app.cdp_base(),
            "dry_run": self.cfg.bool("DRY_RUN"),
        }

    def api_history(self, limit=100):
        app = self.app
        state = self._state()
        try:
            limit = max(1, min(int(limit or 100), 500))
        except (TypeError, ValueError):
            limit = 100
        hist = state.data.get("history") or []
        return {"ok": True, "items": hist[:limit], "total": len(hist)}

    def api_notifications(self):
        app = self.app
        state = self._state()
        items = state.data.get("notifications") or []
        return {"ok": True, "items": items[:60]}

    # ---- 日志 / 轨迹 ----
    def api_logs(self, lines=300):
        app = self.app
        lines_list, size = self.log.read_tail(lines)
        meta = {}
        mp = os.path.join(os.path.dirname(self.log.path), "maintenance.json")
        if os.path.isfile(mp):
            try:
                with open(mp, "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
            except Exception:  # noqa: BLE001
                meta = {}
        mtime = ""
        try:
            mtime = app.iso_local(os.path.getmtime(self.log.path))
        except OSError:
            pass
        return {
            "ok": True,
            "lines": lines_list,
            "size": size,
            "mtime": mtime,
            "archives": app.list_log_archives(self.data_dir),
            "rotation": {
                "hours": self.cfg.int("LOG_ROTATE_HOURS", 24),
                "keep_files": self.cfg.int("LOG_KEEP_FILES", 14),
                "last_rotate": meta.get("last_rotate_at") or "",
                "last_rotate_reason": meta.get("last_rotate_reason") or "",
            },
        }

    def api_log_rotate(self):
        app = self.app
        target = self.log.rotate_now(self.cfg, reason="manual")
        if not target:
            return 400, {"ok": False, "error": "当前日志为空，无需切割"}
        self.log(f"日志已手动切割为 {os.path.basename(target)}")
        return 200, {"ok": True, "message": "日志已切割", "archives": app.list_log_archives(self.data_dir)}

    def logs_file_path(self):
        return self.log.path

    def log_archive_file(self, name):
        app = self.app
        content = app.read_log_archive(name, self.data_dir)
        if content is None:
            return None
        full = os.path.join(app.archive_dir(self.data_dir), name)
        return full, "text/plain; charset=utf-8", name

    def api_journal_runs(self, limit=20):
        app = self.app
        try:
            limit = max(1, min(int(limit or 20), 100))
        except (TypeError, ValueError):
            limit = 20
        return {"ok": True, "items": app.list_journal_runs(self.data_dir, limit)}

    def api_journal_run(self, run_id):
        app = self.app
        data = app.read_journal_run(self.data_dir, run_id)
        if not data:
            return 404, {"ok": False, "error": "轨迹不存在"}
        return 200, {"ok": True, "run": data}

    def journal_file(self, run_id, name):
        app = self.app
        full = app.journal_file_path(self.data_dir, run_id, name)
        if not full:
            return None
        ctype = "image/png" if full.lower().endswith(".png") else ("application/json; charset=utf-8" if full.endswith(".json") else "application/octet-stream")
        return full, ctype

    # ---- 动作 ----
    def api_action_run_now(self, body):
        if self.runner is None:
            return 503, {"ok": False, "error": "当前运行模式不支持立即执行（守护进程未启动）"}
        dry = _base_bool(body.get("dry_run"))
        if self.runner.trigger_run(trigger="manual", dry_run=dry):
            self.log(f"管理界面请求立即执行（dry_run={dry}）")
            return 202, {"ok": True, "status": self.runner.status(), "message": "已加入执行队列"}
        return 409, {"ok": False, "error": "正在运行或已有排队任务，请稍候"}

    def api_login_check(self, body=None):
        app = self.app
        res = app.probe_login(self.cfg, self.log)
        state = self._state()
        state.data["login"] = app.mask_login_view(res)
        state.save()
        state_label = {"logged_in": "已登录", "not_logged_in": "未登录", "security_check": "安全验证", "unreachable": "无法访问"}.get(res.get("state"), res.get("state"))
        self.log(f"登录态检测：{state_label}（{res.get('detail') or ''}）")
        return 200, {"ok": True, "login": app.mask_login_view(res)}

    def api_session_import(self, body):
        app = self.app
        cookies = body.get("cookies")
        if cookies is None and isinstance(body.get("text"), str):
            try:
                cookies = json.loads(body.get("text") or "")
            except Exception:  # noqa: BLE001
                raise ValueError("导入文件不是合法的 JSON")
        if isinstance(cookies, dict):
            if isinstance(cookies.get("cookies"), list):
                cookies = cookies["cookies"]
            elif isinstance(cookies.get("items"), list):
                cookies = cookies["items"]
        if not isinstance(cookies, list) or not cookies:
            raise ValueError("未找到 Cookie 列表（请选择脚本导出的 juejin-cookies.json）")
        clean = []
        for c in cookies[:300]:
            if isinstance(c, dict):
                clean.append({k: c.get(k) for k in ("name", "value", "domain", "path", "secure", "httpOnly", "sameSite", "expires", "expirationDate") if k in c})
        self.log(f"管理界面请求导入掘金登录态（{len(clean)} 个 Cookie）")
        res = app.import_cookies(self.cfg, self._state(), self.log, clean)
        view = app.mask_login_view(res)
        view.update({"accepted": res.get("accepted", 0), "skipped": res.get("skipped", 0), "failed": res.get("failed", 0), "ok": bool(res.get("ok"))})
        return 200, {"ok": True, "login": view, "message": ("登录态导入成功" if res.get("ok") else "Cookie 已写入，但仍未确认登录成功")}

    def api_action_test_webhook(self, body):
        app = self.app
        event = str(body.get("event") or "test").strip()
        if event not in TESTABLE_EVENTS:
            return 400, {"ok": False, "error": f"不支持的事件类型：{event}"}
        payload = app.build_test_payload(event)
        ok = app.deliver_notification(self.cfg, self._state(), payload, self.log, force=True, cooldown=False)
        return 200, {"ok": bool(ok), "sent": bool(ok), "message": ("测试通知已发送" if ok else "未发送：请检查 Webhook URL 配置与网络（详见日志）")}

    def api_action_heartbeat(self):
        app = self.app
        state = self._state()
        ok = app.maybe_send_heartbeat(self.cfg, state, self.log, self.runner, force=True)
        return 200, {"ok": bool(ok), "sent": bool(ok), "message": ("心跳已发送" if ok else "未发送：请检查 Webhook URL 配置与网络（详见日志）")}

    # ---- Agent API 高权限临时 Key ----
    def api_agent_keys(self):
        server = self.agent_server.status() if self.agent_server else {}
        keys = self.agent_store.list_keys() if self.agent_store else []
        return {
            "ok": True,
            "keys": keys,
            "server": server,
            "default_ttl_minutes": juejin_agent_api.DEFAULT_TTL_MINUTES,
            "min_ttl_minutes": juejin_agent_api.MIN_TTL_MINUTES,
            "max_ttl_minutes": juejin_agent_api.MAX_TTL_MINUTES,
            "default_port": juejin_agent_api.DEFAULT_AGENT_PORT,
            "scopes": list(juejin_agent_api.SCOPES),
            "scope_labels": juejin_agent_api.SCOPE_LABELS,
            "has_store": self.agent_store is not None,
        }

    def api_agent_key_create(self, payload):
        if not self.agent_store or not self.agent_server:
            return 500, {"ok": False, "message": "Agent API 未初始化，请确认应用以守护进程模式启动"}
        payload = payload or {}
        try:
            rec, token = self.agent_store.create(
                name=payload.get("name"),
                ttl_minutes=payload.get("ttl_minutes", juejin_agent_api.DEFAULT_TTL_MINUTES),
            )
        except ValueError as exc:
            return 400, {"ok": False, "message": str(exc)}
        except OSError as exc:
            return 500, {"ok": False, "message": f"保存 Key 失败：{exc}"}
        started = self.agent_server.ensure_started()
        status = self.agent_server.status()
        self.log(f"已生成 Agent API 高权限 Key：{rec['name']}（id={rec['id']}，有效期 {rec['ttl_minutes']} 分钟，权限 {','.join(rec['scopes'])}）")
        msg = f"已生成高权限 Key，有效期 {rec['ttl_minutes']} 分钟。明文只显示这一次，请立即复制保存"
        if not started:
            msg += f"。注意：Agent API 监听启动失败（{status.get('error') or '端口不可用'}），请检查端口占用或修改 AGENT_API_PORT"
        return 200, {"ok": True, "key": token, "record": rec, "server": status, "message": msg,
                     "keys": self.agent_store.list_keys()}

    def api_agent_key_revoke(self, payload):
        if not self.agent_store:
            return 500, {"ok": False, "message": "Agent API 未初始化"}
        key_id = str((payload or {}).get("id") or "").strip()
        if not key_id:
            return 400, {"ok": False, "message": "缺少要吊销的 Key id"}
        if not self.agent_store.revoke(key_id):
            return 404, {"ok": False, "message": "Key 不存在或已经吊销"}
        self.log(f"已吊销 Agent API Key：id={key_id}")
        if self.agent_server and self.agent_store.active_count() == 0:
            self.agent_server.stop()
            self.log("Agent 调试 API 已停止监听（当前没有有效 Key）")
        return 200, {"ok": True, "message": "已吊销该 Key，之后用它会返回 401",
                     "keys": self.agent_store.list_keys(),
                     "server": self.agent_server.status() if self.agent_server else {}}

    # ---- 设置 ----
    def api_settings_get(self):
        app = self.app
        cfg = self.cfg
        url = (cfg.get("WEBHOOK_URL") or "").strip()
        surl = (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip()
        times, _ = app.normalize_run_times(cfg.get("RUN_TIMES") or app.DEFAULTS["RUN_TIMES"])
        out = {
            "ok": True,
            "run_times": ",".join(times),
            "run_jitter_min": cfg.int("RUN_JITTER_MIN", 20),
            "retry_cooldown_min": cfg.int("RETRY_COOLDOWN_MIN", 30),
            "max_retries": cfg.int("MAX_RETRIES", 2),
            "webhook_url_set": bool(url),
            "webhook_url_masked": app.mask_secret(url),
            "webhook_special_set": bool(surl),
            "webhook_special_masked": app.mask_secret(surl),
            "notify_cooldown_hours": cfg.int("NOTIFY_COOLDOWN_HOURS", 6),
            "heartbeat_interval_min": cfg.int("HEARTBEAT_INTERVAL_MIN", 30),
            "log_rotate_hours": cfg.int("LOG_ROTATE_HOURS", 24),
            "log_keep_files": cfg.int("LOG_KEEP_FILES", 14),
            "journal_retention_days": cfg.int("JOURNAL_RETENTION_DAYS", 30),
            "cdp_base": app.cdp_base(),
            "data_dir": self.data_dir,
        }
        for api_key, env_key in BOOL_FIELDS:
            out[api_key] = cfg.bool(env_key)
        return out

    def api_settings_save(self, body):
        app = self.app
        updates = {}
        errors = []
        if "run_times" in body:
            times, bad = app.normalize_run_times(body.get("run_times"))
            if bad:
                errors.append("运行时间格式应为 HH:MM（如 08:30），无效项：" + "、".join(bad))
            elif not times:
                errors.append("至少保留一个运行时间")
            else:
                updates["RUN_TIMES"] = ",".join(times)
        for api_key, env_key, lo, hi, label in INT_FIELDS:
            if api_key in body:
                try:
                    val = int(body.get(api_key))
                except (TypeError, ValueError):
                    errors.append(f"{label}应为整数")
                    continue
                if val < lo or val > hi:
                    errors.append(f"{label}应在 {lo}–{hi} 之间")
                    continue
                updates[env_key] = str(val)
        for api_key, env_key in BOOL_FIELDS:
            if api_key in body:
                updates[env_key] = "1" if _base_bool(body.get(api_key)) else "0"
        for clear_key, val_key, env_key, label in (
            ("clear_webhook_url", "webhook_url", "WEBHOOK_URL", "Webhook 接收 URL"),
            ("clear_webhook_special_url", "webhook_special_url", "WEBHOOK_SPECIAL_URL", "Webhook 特殊渠道 URL"),
        ):
            if _base_bool(body.get(clear_key)):
                updates[env_key] = ""
                continue
            new_val = str(body.get(val_key) or "").strip()
            if new_val:
                if not new_val.lower().startswith(("http://", "https://")):
                    errors.append(f"{label}需以 http:// 或 https:// 开头")
                else:
                    updates[env_key] = new_val
        if errors:
            return 400, {"ok": False, "error": "；".join(errors)}
        if updates:
            self.cfg.save(updates)
            keys = ", ".join(sorted(updates.keys()))
            self.log(f"设置已保存：{keys}")
        data = self.api_settings_get()
        data["message"] = "设置已保存"
        return 200, data


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------
if UnixStreamServer is not None:
    class _UnixHTTPServer(ThreadingMixIn, UnixStreamServer):
        address_family = socket.AF_UNIX
        allow_reuse_address = True
        daemon_threads = True
        request_queue_size = 64
else:  # Windows 本地预览不支持 unix socket
    _UnixHTTPServer = None


class _TCPServer(ThreadingMixIn, HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _make_handler(ctx):
    app = ctx.app

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None, head_only=False):
            if isinstance(body, str):
                data = body.encode("utf-8")
            elif isinstance(body, (dict, list)):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            else:
                data = body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if not head_only:
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _json(self, code, payload):
            self._send(code, payload, "application/json; charset=utf-8")

        def _read_body(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return {}
            if length > MAX_BODY_BYTES:
                raise ValueError("请求体过大")
            raw = self.rfile.read(length).decode("utf-8", "replace")
            if not raw.strip():
                return {}
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("请求体应为 JSON 对象")
            return data

        def _serve_file(self, full, ctype, download_name=None, inline=True, head_only=False):
            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._json(404, {"ok": False, "error": "not found"})
            extra = {"Cache-Control": "no-store"}
            if download_name:
                disp = "inline" if inline else "attachment"
                extra["Content-Disposition"] = f"{disp}; filename*=UTF-8''{quote(download_name)}"
            return self._send(200, data, ctype, extra=extra, head_only=head_only)

        def _serve_static(self, filename, ctype, head_only=False, raw_path=""):
            full = os.path.join(web_dir(app), filename)
            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._json(500, {"ok": False, "error": "静态资源缺失，请重新安装应用"})
            extra = {}
            if filename.endswith(".html"):
                base = gateway_base_path(raw_path)
                html = data.decode("utf-8")
                if "<head>" in html:
                    html = html.replace("<head>", f'<head>\n<base href="{base}/">', 1)
                    data = html.encode("utf-8")
                extra["Content-Security-Policy"] = (
                    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                    "connect-src 'self'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'"
                )
                extra["Cache-Control"] = "no-store"
            return self._send(200, data, ctype, extra=extra, head_only=head_only)

        def _route(self, method, head_only=False):
            parsed = urlparse(self.path)
            raw_path = parsed.path
            path = raw_path
            for prefix in PREFIXES:
                if path == prefix:
                    path = "/"
                    break
                if path.startswith(prefix + "/"):
                    path = path[len(prefix):]
                    break
            qs = parse_qs(parsed.query)
            try:
                if method == "GET":
                    if path in STATIC_TYPES:
                        return self._serve_static(*STATIC_TYPES[path], head_only=head_only, raw_path=raw_path)
                    if path == "/api/health":
                        return self._json(200, ctx.api_health())
                    if path == "/api/overview":
                        return self._json(200, ctx.api_overview())
                    if path == "/api/history":
                        return self._json(200, ctx.api_history((qs.get("limit") or ["100"])[0]))
                    if path == "/api/notifications":
                        return self._json(200, ctx.api_notifications())
                    if path == "/api/logs":
                        return self._json(200, ctx.api_logs((qs.get("lines") or ["300"])[0]))
                    if path == "/api/logs/download":
                        full = ctx.logs_file_path()
                        if not os.path.isfile(full):
                            return self._json(404, {"ok": False, "error": "not found", "message": "日志文件还不存在"})
                        return self._serve_file(full, "text/plain; charset=utf-8", download_name="claimer.log", inline=False, head_only=head_only)
                    if path == "/api/logs/archive":
                        found = ctx.log_archive_file((qs.get("name") or [""])[0])
                        if not found:
                            return self._json(404, {"ok": False, "error": "not found", "message": "日志归档不存在"})
                        full, ctype, name = found
                        inline_view = (qs.get("inline") or [""])[0] in ("1", "true", "yes")
                        return self._serve_file(full, ctype, download_name=None if inline_view else name, inline=inline_view, head_only=head_only)
                    if path == "/api/journal/runs":
                        return self._json(200, ctx.api_journal_runs((qs.get("limit") or ["20"])[0]))
                    if path == "/api/journal/run":
                        code, payload = ctx.api_journal_run((qs.get("id") or [""])[0])
                        return self._json(code, payload)
                    if path == "/api/journal/file":
                        found = ctx.journal_file((qs.get("run") or [""])[0], (qs.get("name") or [""])[0])
                        if not found:
                            return self._json(404, {"ok": False, "error": "not found", "message": "轨迹文件不存在"})
                        full, ctype = found
                        return self._serve_file(full, ctype, download_name=None, inline=True, head_only=head_only)
                    if path == "/api/settings":
                        return self._json(200, ctx.api_settings_get())
                    if path == "/api/agent-keys":
                        return self._json(200, ctx.api_agent_keys())
                    if os.path.splitext(path)[1].lower() in (".js", ".css", ".svg", ".png", ".ico"):
                        ctx.log(f"Web 静态资源 404: raw={raw_path} path={path}", "WARN")
                    return self._json(404, {"ok": False, "error": "not found", "path": path})
                if method == "POST":
                    body = self._read_body()
                    if path == "/api/actions/run-now":
                        code, payload = ctx.api_action_run_now(body)
                        return self._json(code, payload)
                    if path == "/api/actions/test-webhook":
                        code, payload = ctx.api_action_test_webhook(body)
                        return self._json(code, payload)
                    if path == "/api/actions/heartbeat":
                        code, payload = ctx.api_action_heartbeat()
                        return self._json(code, payload)
                    if path == "/api/login/check":
                        code, payload = ctx.api_login_check(body)
                        return self._json(code, payload)
                    if path == "/api/session/import":
                        code, payload = ctx.api_session_import(body)
                        return self._json(code, payload)
                    if path == "/api/settings":
                        code, payload = ctx.api_settings_save(body)
                        return self._json(code, payload)
                    if path == "/api/logs/rotate":
                        code, payload = ctx.api_log_rotate()
                        return self._json(code, payload)
                    if path == "/api/agent-keys":
                        code, payload = ctx.api_agent_key_create(body)
                        return self._json(code, payload)
                    if path == "/api/agent-keys/revoke":
                        code, payload = ctx.api_agent_key_revoke(body)
                        return self._json(code, payload)
                    return self._json(404, {"ok": False, "error": "not found", "path": path})
                return self._json(405, {"ok": False, "error": "method not allowed"})
            except ValueError as exc:
                return self._json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                ctx.log.error(f"Web 接口异常 {method} {path}: {exc}\n{traceback.format_exc()}")
                return self._json(500, {"ok": False, "error": "internal error"})

        def do_GET(self):
            self._route("GET")

        def do_HEAD(self):
            self._route("GET", head_only=True)

        def do_POST(self):
            self._route("POST")

    return Handler


def socket_paths(cfg, app):
    raw = (cfg.get("WEB_SOCKETS") or "").strip()
    if raw:
        return [p for p in raw.split(":") if p]
    paths = []
    for env_key in ("TRIM_APPDEST", "TRIM_PKGVAR"):
        base = os.environ.get(env_key)
        if base:
            p = os.path.join(base, "app.sock")
            if p not in paths:
                paths.append(p)
    return paths


class WebServers:
    def __init__(self):
        self.tcp = None
        self.unix = []
        self.urls = []
        self._closed = False
        self.agent_server = None

    def shutdown_all(self):
        if self._closed:
            return
        self._closed = True
        if self.agent_server is not None:
            try:
                self.agent_server.stop()
            except Exception:  # noqa: BLE001
                pass
        if self.tcp is not None:
            try:
                self.tcp.shutdown()
                self.tcp.server_close()
            except Exception:  # noqa: BLE001
                pass
        for srv, path in self.unix:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:  # noqa: BLE001
                pass
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass


def start_servers(app, cfg, log, runner=None, host=None, port=None, bind_sockets=True, tcp=None):
    ctx = WebContext(app, cfg, log, runner)
    handler = _make_handler(ctx)
    res = WebServers()
    try:
        _, agent_srv = juejin_agent_api.start_agent_api(app, cfg, log, runner, ctx)
        res.agent_server = agent_srv
    except Exception as exc:  # noqa: BLE001
        log(f"Agent 调试 API 初始化失败（不影响页面与签到）：{exc}", "WARN")
    if tcp is None:
        tcp = bool(host) or bool(port) or cfg.bool("WEB_TCP")
    if tcp:
        host = (host or (cfg.get("WEB_HOST") or "127.0.0.1")).strip()
        if port is None:
            port = cfg.int("WEB_PORT", 0) or int(os.environ.get("TRIM_SERVICE_PORT") or DEFAULT_WEB_PORT)
        port = int(port)
        try:
            tcp_srv = _TCPServer((host, port), handler)
            th = threading.Thread(target=tcp_srv.serve_forever, kwargs={"poll_interval": 0.3}, name="juejin-claimer-web", daemon=True)
            th.start()
            res.tcp = tcp_srv
            res.urls.append(f"http://{host}:{port}/")
            log(f"Web 管理界面已监听 http://{host}:{port}/")
        except OSError as exc:
            log(f"Web 管理界面无法监听 {host}:{port}: {exc}", "WARN")
    else:
        log(f"Web 管理界面不监听 TCP 端口，仅通过飞牛统一网关访问：{PREFIXES[0]}（unix socket）")
    if bind_sockets and _UnixHTTPServer is None:
        log("当前平台不支持 unix socket，跳过 fnOS 桌面网关 socket 监听", "WARN")
    if bind_sockets and _UnixHTTPServer is not None:
        for sp in socket_paths(cfg, app):
            try:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                if os.path.exists(sp):
                    os.unlink(sp)
                srv = _UnixHTTPServer(sp, handler)
                try:
                    os.chmod(sp, 0o666)
                except OSError:
                    pass
                th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.3}, name="juejin-claimer-web-unix", daemon=True)
                th.start()
                res.unix.append((srv, sp))
                log(f"Web 管理界面已监听 unix socket {sp}")
            except Exception as exc:  # noqa: BLE001
                log(f"Web 管理界面无法监听 unix socket {sp}: {exc}", "WARN")
    if res.tcp is None and not res.unix:
        raise RuntimeError("Web 管理界面没有可用的监听地址")
    atexit.register(res.shutdown_all)
    return res