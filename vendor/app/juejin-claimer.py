#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
掘金每日签到 + 免费抽奖（juejin-claimer）—— 飞牛 fnOS 原生服务。

- 纯 Python 3 标准库，不依赖 Docker、不打包浏览器。
- 通过 CDP（默认 127.0.0.1:16002，飞牛 fygo-browser 网关）驱动飞牛「Chrome 浏览器」，
  在真实页面里完成签到，并在幸运抽奖页只点击「免费」抽奖（不碰 200 矿石付费抽奖），
  同时捕获页面 lottery/draw 响应确认奖品。
- 内嵌 Web 管理界面默认只监听飞牛统一网关的 unix socket（app.sock），不占用页面 TCP 端口。
- 通知发往 Webhook Hub（统一渠道 + 登录丢失 / 无法访问特殊渠道）。

免责声明：本项目为非掘金官方第三方工具，与掘金无任何隶属或合作关系；自动签到/抽奖可能违反
平台规则并带来账号受限风险，仅供个人学习研究，请自行评估并优先手动操作。详见 DISCLAIMER.md。
"""

import argparse
import atexit
import base64
import json
import os
import random
import re
import signal
import socket
import struct
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote, urlparse
from urllib.request import Request, ProxyHandler, build_opener

APP_NAME = "juejin-claimer"
APP_VERSION = "1.1.1"
APP_TITLE = "掘金签到抽奖"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LIB_ID = "juejin_claimer_lib"

SIGNIN_URL = "https://juejin.cn/user/center/signin?from=main_page"
LOTTERY_URL = "https://juejin.cn/user/center/lottery?from=sign_in_success"
HOME_URL = "https://juejin.cn/"
API_TODAY = "https://api.juejin.cn/growth_api/v2/get_today_status?aid=2608&spider=0"
API_POINT = "https://api.juejin.cn/growth_api/v1/get_cur_point?aid=2608&spider=0"
API_LOTTERY_CONFIG = "https://api.juejin.cn/growth_api/v1/lottery_config/get?aid=2608&spider=0"

_LOCAL_OPENER = build_opener(ProxyHandler({}))  # 本机 CDP 不走代理
_HTTP_OPENER = build_opener()                   # 外网默认走系统代理设置

STATUS_TEXT = {
    "success": "成功",
    "failed": "失败",
    "partial": "部分完成",
    "login_lost": "登录丢失",
    "unreachable": "无法访问",
    "dry_run": "试运行",
    "running": "运行中",
}

DEFAULTS = {
    "CDP_BASE": "http://127.0.0.1:16002",
    "CDP_HOST_HEADER": "",
    "RUN_TIMES": "08:30",
    "RUN_JITTER_MIN": "20",
    "RETRY_COOLDOWN_MIN": "30",
    "MAX_RETRIES": "2",
    "WEBHOOK_URL": "",
    "WEBHOOK_SPECIAL_URL": "",
    "NOTIFY_SUCCESS": "1",
    "NOTIFY_FAILURE": "1",
    "NOTIFY_LOGIN_LOST": "1",
    "NOTIFY_UNREACHABLE": "1",
    "NOTIFY_SPECIAL_LOGIN_LOST": "1",
    "NOTIFY_SPECIAL_UNREACHABLE": "1",
    "NOTIFY_COOLDOWN_HOURS": "6",
    "HEARTBEAT_ENABLED": "1",
    "HEARTBEAT_INTERVAL_MIN": "30",
    "WEBHOOK_TIMEOUT": "10",
    "LOG_ROTATE_HOURS": "24",
    "LOG_KEEP_FILES": "14",
    "JOURNAL_RETENTION_DAYS": "30",
    "DRY_RUN": "0",
    "WEB_TCP": "0",
    "WEB_HOST": "127.0.0.1",
    "WEB_PORT": "39394",
    "WEB_SOCKETS": "",
    "KEEP_LAST_RUNS": "200",
}


# ---------------------------------------------------------------------------
# 数据目录 / 配置 / 状态 / 日志
# ---------------------------------------------------------------------------
def resolve_data_dir(explicit=None):
    raw = (explicit or os.environ.get("JUEJIN_CLAIMER_DATA_DIR") or os.environ.get("TRIM_PKGVAR") or "").strip()
    if raw:
        return os.path.abspath(raw)
    return os.path.abspath(os.path.join(BASE_DIR, "..", "..", "data"))


DATA_DIR = resolve_data_dir()


def env_file_path(data_dir=None):
    return os.path.join(data_dir or DATA_DIR, "juejin-claimer.env")


def state_file_path(data_dir=None):
    return os.path.join(data_dir or DATA_DIR, "state.json")


def log_file_path(data_dir=None):
    return os.path.join(data_dir or DATA_DIR, "logs", "claimer.log")


def journal_root(data_dir=None):
    return os.path.join(data_dir or DATA_DIR, "journal")


def now_local():
    return datetime.now()


def iso_local(ts=None):
    dt = datetime.fromtimestamp(ts) if ts is not None else now_local()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def truncate(text, limit=300):
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def mask_secret(url):
    """只保留协议、主机与路径前几段，隐藏 Webhook Token。"""
    url = str(url or "").strip()
    if not url:
        return ""
    try:
        u = urlparse(url)
        segs = [s for s in u.path.split("/") if s]
        if "hook" in segs:
            idx = segs.index("hook")
            keep = segs[: idx + 1] + ["***"]
        elif segs:
            keep = segs[:-1] + ["***"]
        else:
            keep = []
        return f"{u.scheme}://{u.netloc}/" + "/".join(keep)
    except Exception:  # noqa: BLE001
        return "***"


def atomic_write_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class Config:
    """juejin-claimer.env 读写（KEY=VALUE），保留注释行。"""

    def __init__(self, path=None):
        self.path = path or env_file_path()
        self._data = dict(DEFAULTS)
        self._lock = threading.Lock()
        self.load()

    def load(self):
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if k:
                        self._data[k] = v.strip()
        except OSError:
            pass

    def __contains__(self, key):
        return key in self._data

    def get(self, key, default=None):
        if key in self._data:
            return self._data.get(key, "")
        return DEFAULTS.get(key, default) if default is None else default

    def int(self, key, default=0):
        try:
            return int(str(self.get(key, default)).strip())
        except (TypeError, ValueError):
            return int(default)

    def bool(self, key, default=False):
        raw = self.get(key, "1" if default else "0")
        return str(raw).strip().lower() in ("1", "true", "yes", "on", "是")

    def as_dict(self):
        with self._lock:
            return dict(self._data)

    def save(self, updates):
        """只写入白名单 key（由调用方保证），保留原文件注释与其它行。"""
        with self._lock:
            for k, v in updates.items():
                self._data[str(k)] = "" if v is None else str(v)
            lines = []
            existing = []
            if os.path.isfile(self.path):
                try:
                    with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
                        existing = fh.read().splitlines()
                except OSError:
                    existing = []
            remaining = {str(k): ("" if v is None else str(v)) for k, v in updates.items()}
            for line in existing:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    lines.append(line)
                    continue
                key = stripped.split("=", 1)[0].strip()
                if key in remaining:
                    lines.append(f"{key}={remaining.pop(key)}")
                else:
                    lines.append(line)
            for key, val in remaining.items():
                lines.append(f"{key}={val}")
            tmp = self.path + ".tmp"
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(lines).rstrip("\n") + "\n")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.path)


class State:
    def __init__(self, path=None):
        self.path = path or state_file_path()
        self._lock = threading.RLock()
        self.data = {}
        self.load()

    def load(self):
        self.data = {
            "version": 1,
            "history": [],
            "notifications": [],
            "notify": {},
            "schedule": {},
            "retry": {},
            "last_run": {},
            "login": {},
            "heartbeat": {},
        }
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                self.data.update(raw)
        except Exception:  # noqa: BLE001
            pass

    def save(self):
        with self._lock:
            try:
                atomic_write_json(self.path, self.data)
            except OSError:
                pass


class Logger:
    """线程安全、按天/大小自动切割的简单日志器。"""

    def __init__(self, path=None):
        self.path = path or log_file_path()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.lock = threading.Lock()

    def __call__(self, message, level="INFO"):
        self.log(message, level)

    def log(self, message, level="INFO"):
        line = f"[{iso_local()}] [{level}] {message}"
        with self.lock:
            try:
                with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass
        try:
            print(line, flush=True)
        except Exception:  # noqa: BLE001
            pass

    def error(self, message):
        self.log(message, "ERROR")

    def read_tail(self, lines=300):
        lines = max(1, min(int(lines or 300), 500))
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
                data = fh.read().splitlines()
            return data[-lines:], os.path.getsize(self.path)
        except OSError:
            return [], 0

    def rotate_now(self, cfg, reason="manual"):
        return rotate_log_file(self.path, cfg, reason)


def archive_dir(data_dir=None):
    return os.path.join(data_dir or DATA_DIR, "logs", "archive")


def rotate_log_file(log_path, cfg, reason="auto"):
    """把当前日志原子移动到 logs/archive/claimer-YYYYMMDD-HHMMSS.log 并按保留份数清理。"""
    if not os.path.isfile(log_path) or os.path.getsize(log_path) == 0:
        return None
    arch = os.path.join(os.path.dirname(log_path), "archive")
    os.makedirs(arch, exist_ok=True)
    stamp = now_local().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(arch, f"claimer-{stamp}.log")
    idx = 1
    while os.path.exists(target):
        target = os.path.join(arch, f"claimer-{stamp}-{idx}.log")
        idx += 1
    os.replace(log_path, target)
    keep = max(1, cfg.int("LOG_KEEP_FILES", 14))
    try:
        files = [f for f in os.listdir(arch) if f.startswith("claimer-") and f.endswith(".log")]
        # 按修改时间倒序（同一秒内出现 -1/-2 后缀时纯文件名字典序不可靠），保留最新 keep 份
        files.sort(key=lambda f: (os.path.getmtime(os.path.join(arch, f)), f), reverse=True)
        for old in files[keep:]:
            try:
                os.remove(os.path.join(arch, old))
            except OSError:
                pass
    except OSError:
        pass
    meta = {"last_rotate_ts": time.time(), "last_rotate_at": iso_local(), "last_rotate_reason": reason, "last_archive": os.path.basename(target)}
    try:
        atomic_write_json(os.path.join(os.path.dirname(log_path), "maintenance.json"), meta)
    except OSError:
        pass
    return target


def log_maintenance(cfg, log, data_dir=None):
    """按 LOG_ROTATE_HOURS 或文件超过 2MB 自动切割日志。"""
    root = data_dir or DATA_DIR
    lp = log_file_path(root)
    try:
        if not os.path.isfile(lp) or os.path.getsize(lp) == 0:
            return None
        meta_path = os.path.join(os.path.dirname(lp), "maintenance.json")
        meta = {}
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
            except Exception:  # noqa: BLE001
                meta = {}
        hours = max(1, cfg.int("LOG_ROTATE_HOURS", 24))
        last = float(meta.get("last_rotate_ts") or 0)
        age_sec = time.time() - last
        too_big = os.path.getsize(lp) > 2 * 1024 * 1024
        if too_big or age_sec >= hours * 3600:
            target = rotate_log_file(lp, cfg, "size" if too_big else "scheduled")
            if target:
                log(f"日志已切割到 {os.path.basename(target)}")
            return target
    except Exception as exc:  # noqa: BLE001
        log(f"检查日志切割失败（忽略）: {exc}", "WARN")
    return None


def list_log_archives(data_dir=None):
    arch = archive_dir(data_dir)
    out = []
    if not os.path.isdir(arch):
        return out
    for name in sorted(os.listdir(arch), reverse=True):
        if not (name.startswith("claimer-") and name.endswith(".log")):
            continue
        full = os.path.join(arch, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        out.append({"name": name, "size": st.st_size, "mtime": iso_local(st.st_mtime), "mtime_ts": st.st_mtime,
                    "download_url": f"api/logs/archive?name={quote(name)}"})
    return out


def read_log_archive(name, data_dir=None):
    """读取归档日志全文（仅允许 logs/archive 下的 claimer-*.log，防路径穿越）。"""
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    if not (name.startswith("claimer-") and name.endswith(".log")):
        return None
    arch = archive_dir(data_dir)
    full = os.path.realpath(os.path.join(arch, name))
    if os.path.dirname(full) != os.path.realpath(arch) or not os.path.isfile(full):
        return None
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


# ---------------------------------------------------------------------------
# 极简 WebSocket / CDP 客户端（复用飞牛 fygo-browser 网关：只认 loopback Host 头）
# ---------------------------------------------------------------------------
_CDP = {"base": "http://127.0.0.1:16002", "host": "127.0.0.1:16002"}


def configure_cdp(cfg):
    base = (cfg.get("CDP_BASE") or DEFAULTS["CDP_BASE"]).strip().rstrip("/")
    u = urlparse(base)
    port = u.port or (443 if u.scheme == "https" else 80)
    host_header = (cfg.get("CDP_HOST_HEADER") or f"127.0.0.1:{port}").strip()
    _CDP["base"] = base
    _CDP["host"] = host_header


def cdp_base():
    return _CDP["base"]


def cdp_host_header():
    return _CDP["host"]


def rewrite_ws_url(ws_url, base=None):
    ws_url = ws_url or ""
    base = base or cdp_base()
    bu = urlparse(base)
    p = urlparse(ws_url)
    scheme = "wss" if bu.scheme == "https" else "ws"
    return f"{scheme}://{bu.netloc}{p.path}" + (("?" + p.query) if p.query else "")


class WS:
    def __init__(self, url, timeout=20, host_header=None):
        u = urlparse(url)
        self.host = u.hostname
        self.port = u.port or (443 if u.scheme == "wss" else 80)
        self.path = u.path + (("?" + u.query) if u.query else "")
        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        host_line = host_header or f"{self.host}:{self.port}"
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {host_line}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake 失败")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("WebSocket 握手被拒: %r" % head[:200])

    def _send_frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def send(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("WebSocket 连接被关闭")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        data = b""
        while True:
            b1, b2 = self._recv_exact(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(ln) if ln else b""
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x9:      # ping -> pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:      # close
                raise ConnectionError("WebSocket 被对端关闭")
            if opcode == 0xA:      # pong
                continue
            data += payload
            if fin:
                return data.decode("utf-8", "replace")

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


class CDP:
    def __init__(self, ws_url, timeout=30):
        self.ws = WS(rewrite_ws_url(ws_url), host_header=cdp_host_header(), timeout=timeout)
        self.id = 0

    def call(self, method, params=None, timeout=30):
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} 错误: {msg['error']}")
                return msg.get("result") or {}
            # 其他消息（事件 / 其他 id）忽略
        raise TimeoutError(f"CDP {method} 超时")

    def close(self):
        self.ws.close()


def cdp_http_json(path, method="GET", timeout=10):
    req = Request(cdp_base() + path, headers={"Host": cdp_host_header()}, method=method)
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def cdp_http_text(path, method="GET", timeout=10):
    req = Request(cdp_base() + path, headers={"Host": cdp_host_header()}, method=method)
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def cdp_version(timeout=6):
    return cdp_http_json("/json/version", timeout=timeout)


def cdp_list_targets(timeout=10):
    return cdp_http_json("/json/list", timeout=timeout)


def cdp_new_tab(url="about:blank"):
    return cdp_http_json("/json/new?" + quote(url, safe=""), method="PUT", timeout=15)


def cdp_close_tab(tab_id, log=None):
    if not tab_id:
        return
    try:
        targets = cdp_list_targets()
        others = [t for t in targets if t.get("type") == "page" and t.get("id") != tab_id]
        if not others:
            if log:
                log("临时标签是浏览器里最后一个标签，保留不关（避免 Chrome 退出）")
            return
        cdp_http_text(f"/json/close/{tab_id}", timeout=10)
    except Exception as exc:  # noqa: BLE001
        if log:
            log(f"关闭临时标签失败（忽略）: {exc}", "WARN")


# ---------------------------------------------------------------------------
# 页面 JS 与封装
# ---------------------------------------------------------------------------
JS_SNAPSHOT = r"""
(function(){
  var b=document.body;
  var text=b?(b.innerText||''):'';
  return JSON.stringify({href:location.href,title:document.title||'',readyState:document.readyState,text:text.slice(0,4000)});
})()
"""

JS_DISMISS = r"""
(function(){
  var els=document.querySelectorAll('button,[role="button"],a');
  for(var i=0;i<els.length;i++){
    var t=(els[i].innerText||'').replace(/\s+/g,' ').trim();
    if(t==='我知道了'||t==='知道了'||t==='我已知晓'){
      var r=els[i].getBoundingClientRect(); var s=getComputedStyle(els[i]);
      if(r.width>2&&r.height>2&&s.display!=='none'&&s.visibility!=='hidden'){ els[i].click(); return t; }
    }
  }
  return '';
})()
"""

JS_PROBE = r"""
(async function(){
  function vis(el){try{var r=el.getBoundingClientRect();var s=getComputedStyle(el);return r.width>2&&r.height>2&&s.display!=='none'&&s.visibility!=='hidden';}catch(e){return false;}}
  var text=(document.body?document.body.innerText:'');
  var out={href:location.href,title:document.title||'',readyState:document.readyState,text:text.slice(0,1000),
    accessError:/访问异常/.test(text),
    captchaHint:/安全验证|人机验证|验证码|拖动滑块|请完成验证/.test(text),
    hasLoginEntry:false,hasAvatar:false,hasSigninBtn:false,hasSignedinBtn:false,
    signedToday:null,point:null,freeCount:null,todayRaw:'',pointRaw:'',configRaw:''};
  var els=document.querySelectorAll('button,a,[role="button"]');
  for(var i=0;i<els.length;i++){
    if(!vis(els[i])) continue;
    var t=(els[i].innerText||'').replace(/\s+/g,' ').trim();
    if(t==='登录'||t==='登录 / 注册'||t==='登录/注册'||t==='立即登录') out.hasLoginEntry=true;
  }
  out.hasAvatar=!!document.querySelector('.nav-item .avatar, .avatar-wrapper, .user-avatar, img.avatar, .author-avatar');
  out.hasSigninBtn=!!document.querySelector('button.signin, .signin.btn');
  out.hasSignedinBtn=!!document.querySelector('button.signedin, .signedin.btn');
  function get(url){return fetch(url,{credentials:'include'}).then(function(r){return r.text();}).catch(function(e){return JSON.stringify({__error:String(e)});});}
  try{ out.todayRaw=await get('__API_TODAY__'); }catch(e){}
  try{ out.pointRaw=await get('__API_POINT__'); }catch(e){}
  try{ out.configRaw=await get('__API_CONFIG__'); }catch(e){}
  try{ var tj=JSON.parse(out.todayRaw); if(tj&&tj.err_no===0&&tj.data&&typeof tj.data==='object'){ out.signedToday=!!tj.data.check_in_done; } }catch(e){}
  try{ var pj=JSON.parse(out.pointRaw); if(pj&&pj.err_no===0){ out.point=(typeof pj.data==='number')?pj.data:(pj.data&&pj.data.point!=null?pj.data.point:null); } }catch(e){}
  try{ var cj=JSON.parse(out.configRaw); if(cj&&cj.err_no===0&&cj.data&&typeof cj.data.free_count==='number'){ out.freeCount=cj.data.free_count; } }catch(e){}
  return JSON.stringify(out);
})()
""".replace("__API_TODAY__", API_TODAY).replace("__API_POINT__", API_POINT).replace("__API_CONFIG__", API_LOTTERY_CONFIG)

JS_FETCH_TEXT = r"""
(async function(url){
  try{ var r=await fetch(url,{credentials:'include'}); var t=await r.text(); return t.slice(0,4000); }
  catch(e){ return JSON.stringify({__error:String(e)}); }
})
"""

JS_FIND_SIGN = r"""
(function(){
  function norm(s){return (s||'').replace(/\s+/g,' ').trim();}
  function box(el){el.scrollIntoView({block:'center',inline:'center'});var r=el.getBoundingClientRect();return {w:r.width,h:r.height,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)};}
  var done=document.querySelector('button.signedin, .signedin.btn');
  if(done){ return JSON.stringify({ok:false,signed:true,text:norm(done.innerText||'已签到')}); }
  var found=document.querySelector('button.signin, .signin.btn');
  if(!found){
    var els=document.querySelectorAll('button,a,[role="button"]');
    var signedText=false;
    for(var i=0;i<els.length;i++){
      var t=norm(els[i].innerText||'');
      if(t==='立即签到'||t==='签到'){ found=els[i]; break; }
      if(t==='已签到'||t==='今日已签到'){ signedText=true; }
    }
    if(!found && signedText){ return JSON.stringify({ok:false,signed:true,text:'已签到'}); }
  }
  if(!found){ return JSON.stringify({ok:false,signed:false}); }
  var b=box(found);
  if(b.w<=2||b.h<=2){ return JSON.stringify({ok:false,signed:false}); }
  var dis=!!found.disabled||found.getAttribute('aria-disabled')==='true';
  return JSON.stringify({ok:true,signed:false,disabled:dis,x:b.x,y:b.y,text:norm(found.innerText||'').slice(0,30)});
})()
"""

JS_LOTTERY_STATE = r"""
(function(){
  function norm(s){return (s||'').replace(/\s+/g,' ').trim();}
  function vis(el){try{var r=el.getBoundingClientRect();var s=getComputedStyle(el);return r.width>2&&r.height>2&&s.display!=='none'&&s.visibility!=='hidden';}catch(e){return false;}}
  var body=(document.body?document.body.innerText:'');
  var out={href:location.href,title:document.title||'',readyState:document.readyState,text:body.slice(0,1000),items:[],
    freeCount:null,alreadyDrawnHint:false,accessError:false,captchaHint:false,hasTurntable:false};
  out.accessError=/访问异常/.test(body);
  out.captchaHint=/安全验证|人机验证|验证码|拖动滑块|请完成验证/.test(body);
  out.alreadyDrawnHint=/今日已抽奖|今日已抽完|明天再来|明日再来|免费次数已用完|次数已用完|已抽过/.test(body);
  var m=body.match(/免费(?:抽奖)?次数[^\d]{0,8}(\d+)/);
  if(m){ out.freeCount=parseInt(m[1],10); }
  var seen=[];
  var nodes=document.querySelectorAll('#turntable-item-0, [id^="turntable-item-"], .turntable-item, .lottery-item');
  for(var i=0;i<nodes.length;i++){
    var el=nodes[i];
    if(seen.indexOf(el)>=0) continue; seen.push(el);
    var r=el.getBoundingClientRect();
    var t=norm(el.innerText||'');
    var freeEl=el.querySelector('.text-free, [class*="text-free"], [class*="free"]');
    var hasFree=!!freeEl || /免费/.test(t);
    var paid=/单抽\s*200|200\s*矿石|十连/.test(t);
    var cls=(typeof el.className==='string')?el.className:'';
    out.items.push({id:el.id||'',cls:cls.slice(0,140),text:t.slice(0,140),hasFree:hasFree,paid:paid,visible:vis(el),x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2),w:Math.round(r.width),h:Math.round(r.height)});
  }
  var btns=document.querySelectorAll('button,[role="button"],a');
  for(var j=0;j<btns.length;j++){
    var b=btns[j];
    if(seen.indexOf(b)>=0) continue;
    var bt=norm(b.innerText||'');
    if(bt && bt.length<=40 && /免费抽奖|免费抽一次/.test(bt) && vis(b)){
      var br=b.getBoundingClientRect();
      out.items.push({id:b.id||'',cls:('btn '+(typeof b.className==='string'?b.className:'')).slice(0,140),text:bt,hasFree:true,paid:false,visible:true,x:Math.round(br.left+br.width/2),y:Math.round(br.top+br.height/2),w:Math.round(br.width),h:Math.round(br.height)});
    }
  }
  out.hasTurntable=out.items.length>0;
  return JSON.stringify(out);
})()
"""

JS_PREPARE_TARGET = r"""
(function(t){
  function norm(s){return (s||'').replace(/\s+/g,' ').trim();}
  var el=null;
  if(t.id){ try{ el=document.getElementById(t.id); }catch(e){} }
  if(!el){
    var nodes=document.querySelectorAll('#turntable-item-0, [id^="turntable-item-"], .turntable-item, .lottery-item, button, [role="button"], a');
    for(var i=0;i<nodes.length;i++){
      var n=nodes[i]; var nt=norm(n.innerText||''); var cls=(typeof n.className==='string')?n.className:'';
      if(t.cls && cls===t.cls && nt===t.text){ el=n; break; }
      if(t.text && nt===t.text && /免费/.test(nt)){ el=n; break; }
    }
  }
  if(!el) return JSON.stringify({ok:false});
  el.scrollIntoView({block:'center',inline:'center'});
  var r=el.getBoundingClientRect();
  if(r.width<=2||r.height<=2) return JSON.stringify({ok:false});
  var dis=!!el.disabled||el.getAttribute('aria-disabled')==='true';
  return JSON.stringify({ok:true,disabled:dis,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2),text:norm(el.innerText||'').slice(0,40)});
})(__TARGET__)
"""

JS_INSTALL_HOOK = r"""
(function(){
  if(window.__jjHook){ return 'already'; }
  window.__jjHook=true;
  window.__jjCaptured=[];
  function push(url, body){ try{ window.__jjCaptured.push({url:String(url||'').slice(0,300), body:String(body||'').slice(0,4000), ts:Date.now()}); }catch(e){} }
  try{
    var of=window.fetch;
    if(of){
      window.fetch=function(input, init){
        var u=(typeof input==='string')?input:((input&&input.url)||'');
        return of.apply(this, arguments).then(function(res){
          try{ if(/lottery\/(draw|ten_draw)/.test(u)){ res.clone().text().then(function(t){push(u,t);}).catch(function(){}); } }catch(e){}
          return res;
        });
      };
    }
  }catch(e){}
  try{
    var oo=XMLHttpRequest.prototype.open, os=XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open=function(method,url){ try{ this.__jjUrl=url; }catch(e){} return oo.apply(this, arguments); };
    XMLHttpRequest.prototype.send=function(){
      var xhr=this;
      try{ xhr.addEventListener('load', function(){ try{ if(/lottery\/(draw|ten_draw)/.test(String(xhr.__jjUrl||''))) push(xhr.__jjUrl, xhr.responseText); }catch(e){} }); }catch(e){}
      return os.apply(this, arguments);
    };
  }catch(e){}
  return 'hooked';
})()
"""

JS_GET_CAPTURED = r"""
(function(){
  try{ return JSON.stringify(window.__jjCaptured||[]); }catch(e){ return '[]'; }
})()
"""

JS_MODAL_INFO = r"""
(function(){
  var body=(document.body?document.body.innerText:'').slice(0,4000);
  var m=body.match(/恭喜[^\n]{0,60}/);
  var modals=[];
  var nodes=document.querySelectorAll('[class*="modal"] [class*="title"], [class*="modal"] [class*="content"], [class*="modal"] [class*="desc"], .reward-name, [class*="lottery-result"], [class*="prize"]');
  for(var i=0;i<nodes.length && modals.length<6;i++){
    var t=(nodes[i].innerText||'').replace(/\s+/g,' ').trim();
    if(t && t.length<80 && modals.indexOf(t)<0) modals.push(t);
  }
  return JSON.stringify({hint:m?m[0]:'',modals:modals,accessError:/访问异常/.test(body),captchaHint:/安全验证|人机验证|验证码|拖动滑块|请完成验证/.test(body)});
})()
"""

JS_FIND_CLAIM_BTN = r"""
(function(){
  var els=document.querySelectorAll('.submit, button, [role="button"], a');
  function norm(s){return (s||'').replace(/\s+/g,' ').trim();}
  for(var i=0;i<els.length;i++){
    var t=norm(els[i].innerText||'');
    if(/^(收下奖励|收下|开心收下|领取奖励)$/.test(t)){
      var r=els[i].getBoundingClientRect(); var s=getComputedStyle(els[i]);
      if(r.width>2&&r.height>2&&s.display!=='none'&&s.visibility!=='hidden'){
        els[i].scrollIntoView({block:'center'});
        r=els[i].getBoundingClientRect();
        return JSON.stringify({ok:true,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2),text:t});
      }
    }
  }
  return JSON.stringify({ok:false});
})()
"""


def _load_json(raw, default=None):
    try:
        return json.loads(raw or "")
    except Exception:  # noqa: BLE001
        return default if default is not None else {}


class Page:
    def __init__(self, tab, log):
        self.tab = tab or {}
        self.tab_id = self.tab.get("id")
        self.log = log
        self.cdp = CDP(self.tab.get("webSocketDebuggerUrl"))

    def close(self):
        try:
            self.cdp.close()
        except Exception:  # noqa: BLE001
            pass

    def eval_js(self, expr, timeout=20, await_promise=False):
        r = self.cdp.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": await_promise},
            timeout=timeout,
        )
        if r.get("exceptionDetails"):
            raise RuntimeError(f"页面脚本异常: {truncate(json.dumps(r['exceptionDetails'], ensure_ascii=False), 300)}")
        return (r.get("result") or {}).get("value")

    def snapshot(self):
        return _load_json(self.eval_js(JS_SNAPSHOT), {"href": "", "title": "", "readyState": "", "text": ""})

    def screenshot(self, path):
        try:
            r = self.cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True}, timeout=20)
            data = (r or {}).get("data") or ""
            if not data:
                self.log("截图为空（页面可能没有可绘制内容）", "WARN")
                return None
            raw = base64.b64decode(data)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(raw)
            return path
        except Exception as exc:  # noqa: BLE001
            self.log(f"保存截图失败（忽略）: {exc}", "WARN")
            return None

    def goto(self, url, timeout=30):
        self.cdp.call("Page.enable", timeout=10)
        try:
            self.cdp.call("Page.navigate", {"url": url}, timeout=15)
        except Exception as exc:  # noqa: BLE001
            self.log(f"Page.navigate 异常（继续轮询）: {exc}", "WARN")
        deadline = time.time() + timeout
        started = time.time()
        snap = {}
        while time.time() < deadline:
            time.sleep(0.7)
            try:
                snap = self.snapshot()
            except Exception as exc:  # noqa: BLE001
                snap = {"href": "", "title": "", "readyState": "", "text": "", "error": str(exc)}
                continue
            if snap.get("readyState") == "complete" and snap.get("href") and snap.get("href") != "about:blank" and time.time() - started >= 1.2:
                return snap
        return snap

    def click_at(self, x, y):
        for ev in ("mouseMoved", "mousePressed", "mouseReleased"):
            params = {"type": ev, "x": float(x), "y": float(y), "button": "left", "clickCount": 1}
            self.cdp.call("Input.dispatchMouseEvent", params, timeout=15)
            time.sleep(0.06)

    def dismiss(self):
        try:
            return self.eval_js(JS_DISMISS) or ""
        except Exception:  # noqa: BLE001
            return ""

    def probe(self):
        return _load_json(self.eval_js(JS_PROBE, timeout=25, await_promise=True), {})

    def fetch_text(self, url, timeout=20):
        expr = JS_FETCH_TEXT + "(" + json.dumps(url) + ")"
        try:
            return self.eval_js(expr, timeout=timeout, await_promise=True) or ""
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"__error": str(exc)})

    def lottery_state(self):
        return _load_json(self.eval_js(JS_LOTTERY_STATE), {"items": []})

    def find_sign_button(self):
        return _load_json(self.eval_js(JS_FIND_SIGN), {"ok": False})

    def prepare_target(self, target):
        expr = JS_PREPARE_TARGET.replace("__TARGET__", json.dumps(target or {}, ensure_ascii=False))
        return _load_json(self.eval_js(expr), {"ok": False})


# ---------------------------------------------------------------------------
# 解析与判定（纯函数，便于单测）
# ---------------------------------------------------------------------------
def parse_api_json(raw):
    obj = _load_json(raw, None)
    return obj if isinstance(obj, dict) else None


def classify_probe(probe):
    """根据页面与页面内接口结果判断登录态与签到状态。"""
    probe = probe or {}
    out = {
        "state": "not_logged_in",
        "detail": "",
        "signed_today": probe.get("signedToday"),
        "point": probe.get("point"),
        "free_count": probe.get("freeCount"),
        "has_signin_btn": bool(probe.get("hasSigninBtn")),
        "has_signedin_btn": bool(probe.get("hasSignedinBtn")),
    }
    if probe.get("captchaHint"):
        out["state"] = "security_check"
        out["detail"] = "页面出现安全验证/验证码，请先在飞牛 Chrome 浏览器手动完成验证"
        return out
    if probe.get("accessError"):
        out["state"] = "security_check"
        out["detail"] = "页面出现「访问异常」，可能触发风控，请稍后或手动打开掘金完成验证"
        return out
    if probe.get("signedToday") is not None:
        out["state"] = "logged_in"
        out["detail"] = "已登录（今日已签到）" if probe.get("signedToday") else "已登录（今日未签到）"
        return out
    if probe.get("hasSigninBtn") or probe.get("hasSignedinBtn"):
        out["state"] = "logged_in"
        out["detail"] = "已登录"
        return out
    if probe.get("hasLoginEntry"):
        out["state"] = "not_logged_in"
        out["detail"] = "页面显示登录入口，未登录掘金账号"
        return out
    if probe.get("point") is not None:
        out["state"] = "logged_in"
        out["detail"] = "已登录"
        return out
    if probe.get("hasAvatar") and not probe.get("hasLoginEntry"):
        out["state"] = "logged_in"
        out["detail"] = "已登录"
        return out
    out["state"] = "not_logged_in"
    out["detail"] = "未能确认登录态（未检测到签到入口或用户信息）"
    return out


def choose_draw_target(lottery):
    """根据抽奖页状态决定是否点击免费抽奖。只点带免费标记且不含付费字样的项，绝不点 200 矿石付费抽奖。"""
    lottery = lottery or {}
    items = [it for it in (lottery.get("items") or []) if it.get("visible")]
    # 双重保险：同时带「免费」和「单抽 200 / 200 矿石 / 十连」的容器可能是整个抽奖区，不点击；宁可失败也不误点付费
    free_items = [it for it in items if it.get("hasFree") and not it.get("paid")]
    if free_items:
        free_items.sort(key=lambda it: (0 if it.get("id") == "turntable-item-0" else 1,
                                        0 if "turntable" in str(it.get("cls") or "") else 1))
        return {"action": "draw", "target": free_items[0], "reason": "检测到免费抽奖按钮"}
    free_count = lottery.get("freeCount")
    if isinstance(free_count, int) and free_count == 0:
        return {"action": "already", "reason": "今日免费抽奖次数已用完"}
    if lottery.get("alreadyDrawnHint"):
        return {"action": "already", "reason": "页面提示今日已抽奖/次数已用完"}
    if isinstance(free_count, int) and free_count > 0:
        return {"action": "none", "reason": f"页面显示免费次数 {free_count}，但未确认带「免费」标记的抽奖按钮（为避免误点付费抽奖未点击）"}
    if any(it.get("paid") for it in items):
        return {"action": "already", "reason": "仅剩付费抽奖（单抽 200 矿石），今日免费次数已用完"}
    return {"action": "none", "reason": "未找到免费抽奖按钮"}


def parse_draw_response(body):
    """解析掘金 lottery/draw 响应，提取奖品或错误分类。"""
    out = {"ok": False, "prize": "", "err_no": None, "err_msg": "", "already": False, "login_lost": False}
    obj = _load_json(body, None)
    if not isinstance(obj, dict):
        return out
    err_no = obj.get("err_no")
    msg = str(obj.get("err_msg") or obj.get("message") or "")
    out["err_no"] = err_no
    out["err_msg"] = msg
    if err_no == 0:
        data = obj.get("data")
        prize = ""
        if isinstance(data, dict):
            prize = data.get("lottery_name") or data.get("prize_name") or ""
            if not prize:
                bases = data.get("LotteryBases") or data.get("lottery_bases") or []
                if isinstance(bases, list):
                    prize = "、".join(str(b.get("lottery_name") or "") for b in bases if isinstance(b, dict) and b.get("lottery_name"))
        out["prize"] = str(prize or "未知奖品")
        out["ok"] = True
        return out
    if any(k in msg for k in ("已用完", "已抽", "次数", "上限", "明天", "明日", "不足")):
        out["already"] = True
    if any(k.lower() in msg.lower() for k in ("登录", "未登录", "token", "认证", "会话")):
        out["login_lost"] = True
    return out


def pick_draw_capture(captured):
    """从页面捕获列表中找 lottery/draw 响应并解析。"""
    if not isinstance(captured, list):
        return None
    for item in reversed(captured):
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "")
        if not re.search(r"lottery/(draw|ten_draw)", url):
            continue
        parsed = parse_draw_response(item.get("body") or "")
        if parsed.get("err_no") is not None:
            return parsed
    return None


def parse_point_text(raw):
    obj = parse_api_json(raw)
    if obj and obj.get("err_no") == 0:
        d = obj.get("data")
        if isinstance(d, (int, float)):
            return int(d)
        if isinstance(d, dict) and isinstance(d.get("point"), (int, float)):
            return int(d["point"])
    return None


def parse_today_text(raw):
    obj = parse_api_json(raw)
    if obj and obj.get("err_no") == 0 and isinstance(obj.get("data"), dict):
        return bool(obj["data"].get("check_in_done"))
    return None


def mask_login_view(login):
    if not isinstance(login, dict):
        return {}
    return {k: login.get(k) for k in ("state", "detail", "time", "ts", "signed_today")}


# ---------------------------------------------------------------------------
# 运行轨迹（每一步截图日志）
# ---------------------------------------------------------------------------
def safe_run_id(value):
    return bool(value) and bool(re.match(r"^[0-9A-Za-z_-]{1,64}$", str(value)))


class Journal:
    def __init__(self, data_dir, run_id, trigger="manual", log=None):
        self.data_dir = data_dir
        self.run_id = run_id if safe_run_id(run_id) else uuid.uuid4().hex[:12]
        self.dir = os.path.join(journal_root(data_dir), self.run_id)
        os.makedirs(self.dir, exist_ok=True)
        self.log = log
        self.data = {
            "run_id": self.run_id,
            "trigger": trigger,
            "started_at": iso_local(),
            "started_ts": time.time(),
            "finished_at": "",
            "status": "running",
            "summary": "",
            "steps": [],
        }
        self._save()

    def _save(self):
        try:
            atomic_write_json(os.path.join(self.dir, "journal.json"), self.data)
        except OSError:
            pass

    def add(self, title, msg="", level="info", page=None, click=None, url=""):
        n = len(self.data["steps"]) + 1
        shot = ""
        if page is not None:
            fname = f"step-{n:02d}.png"
            path = os.path.join(self.dir, fname)
            if page.screenshot(path):
                shot = fname
        step = {
            "n": n,
            "title": str(title or ""),
            "time": now_local().strftime("%H:%M:%S"),
            "ts": time.time(),
            "level": level,
            "msg": truncate(msg, 500),
            "click": click or None,
            "url": truncate(url, 300),
            "shot": shot,
        }
        self.data["steps"].append(step)
        self._save()
        if self.log:
            self.log(f"[轨迹 {self.run_id}] 步骤{n} {title}" + (f"：{truncate(msg, 160)}" if msg else ""), "INFO" if level == "info" else level.upper())
        return step

    def finish(self, status, summary):
        self.data["finished_at"] = iso_local()
        self.data["finished_ts"] = time.time()
        self.data["status"] = status
        self.data["summary"] = truncate(summary, 500)
        self._save()


def prune_journals(cfg, data_dir=None, keep_max=30):
    root = journal_root(data_dir)
    if not os.path.isdir(root):
        return
    days = max(0, cfg.int("JOURNAL_RETENTION_DAYS", 30))
    now_ts = time.time()
    entries = []
    for name in os.listdir(root):
        full = os.path.join(root, name)
        if not os.path.isdir(full) or not safe_run_id(name):
            continue
        try:
            st = os.stat(full)
        except OSError:
            continue
        entries.append((st.st_mtime, name))
    entries.sort(reverse=True)
    kept = 0
    for mtime, name in entries:
        try:
            jf = os.path.join(root, name, "journal.json")
            if os.path.isfile(jf):
                with open(jf, "r", encoding="utf-8") as fh:
                    if (json.load(fh) or {}).get("status") == "running":
                        continue
        except Exception:  # noqa: BLE001
            pass
        old_by_age = bool(days) and (now_ts - mtime) > days * 86400
        if kept < keep_max and not old_by_age:
            kept += 1
            continue
        import shutil
        shutil.rmtree(os.path.join(root, name), ignore_errors=True)


def list_journal_runs(data_dir=None, limit=20):
    root = journal_root(data_dir)
    out = []
    if not os.path.isdir(root):
        return out
    names = [n for n in os.listdir(root) if safe_run_id(n) and os.path.isdir(os.path.join(root, n))]
    names.sort(reverse=True)
    for name in names[: max(1, int(limit or 20))]:
        jf = os.path.join(root, name, "journal.json")
        if not os.path.isfile(jf):
            continue
        try:
            with open(jf, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:  # noqa: BLE001
            continue
        steps = data.get("steps") or []
        out.append({
            "run_id": name,
            "started_at": data.get("started_at") or "",
            "finished_at": data.get("finished_at") or "",
            "status": data.get("status") or "",
            "summary": data.get("summary") or "",
            "trigger": data.get("trigger") or "",
            "step_count": len(steps),
            "shot_count": sum(1 for s in steps if s.get("shot")),
        })
    return out


def read_journal_run(data_dir, run_id):
    if not safe_run_id(run_id):
        return None
    jf = os.path.join(journal_root(data_dir), run_id, "journal.json")
    if not os.path.isfile(jf):
        return None
    try:
        with open(jf, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:  # noqa: BLE001
        return None
    for step in data.get("steps") or []:
        shot = step.get("shot") or ""
        step["shot_url"] = f"api/journal/file?run={quote(run_id)}&name={quote(shot)}" if shot else ""
    return data


def journal_file_path(data_dir, run_id, name):
    if not safe_run_id(run_id) or not name or "/" in name or "\\" in name or ".." in name:
        return None
    base = os.path.realpath(os.path.join(journal_root(data_dir), run_id))
    full = os.path.realpath(os.path.join(base, name))
    if os.path.dirname(full) != base or not os.path.isfile(full):
        return None
    if not (name == "journal.json" or name.lower().endswith((".png", ".jpg", ".jpeg"))):
        return None
    return full


# ---------------------------------------------------------------------------
# Webhook Hub 通知
# ---------------------------------------------------------------------------
EVENT_LABELS = {
    "run_success": "签到抽奖成功",
    "run_failed": "签到抽奖失败",
    "login_lost": "登录丢失",
    "unreachable": "无法访问",
    "heartbeat": "心跳",
    "test": "测试",
}
EVENT_SWITCH_KEYS = {
    "run_success": "NOTIFY_SUCCESS",
    "run_failed": "NOTIFY_FAILURE",
    "login_lost": "NOTIFY_LOGIN_LOST",
    "unreachable": "NOTIFY_UNREACHABLE",
}
SPECIAL_EVENT_SWITCH_KEYS = {
    "login_lost": "NOTIFY_SPECIAL_LOGIN_LOST",
    "unreachable": "NOTIFY_SPECIAL_UNREACHABLE",
}


def event_label(event):
    return EVENT_LABELS.get(event or "", event or "未知")


def _base_payload(event, level, message, now=None, **extra):
    now = now or now_local()
    payload = {
        "source": APP_NAME,
        "app": f"{APP_NAME}/{APP_VERSION}",
        "event": event,
        "level": level,
        "message": truncate(message, 1500),
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "host": socket.gethostname(),
    }
    payload.update(extra)
    return payload


def build_success_payload(result, now=None):
    now = now or now_local()
    parts = []
    if result.get("signed_now"):
        parts.append("签到成功" + (f"（+{result.get('sign_gain')} 矿石）" if result.get("sign_gain") else ""))
    elif result.get("signed_today"):
        parts.append("今日已签到")
    if result.get("lottery_done"):
        parts.append(f"免费抽奖获得「{result.get('prize') or '未知奖品'}」")
    elif result.get("already_drawn"):
        parts.append("免费抽奖次数已用完（今日已抽或无需再抽）")
    ore = ""
    if result.get("ore_after") is not None:
        ore = f"，当前矿石 {result.get('ore_after')}"
    message = "掘金每日任务完成：" + "；".join(parts or ["无待处理事项"]) + ore
    return _base_payload("run_success", "info", message, now,
                         prize=result.get("prize") or "",
                         signed=bool(result.get("signed_today")),
                         signed_now=bool(result.get("signed_now")),
                         lottery_done=bool(result.get("lottery_done")),
                         already_drawn=bool(result.get("already_drawn")),
                         ore=int(result["ore_after"]) if isinstance(result.get("ore_after"), (int, float)) else None)


def build_failure_payload(result, now=None):
    now = now or now_local()
    detail = result.get("message") or "未知原因"
    message = f"掘金每日任务失败：{detail}。时间 {now.strftime('%Y-%m-%d %H:%M:%S')}，详情见 NAS 日志"
    return _base_payload("run_failed", "error", message, now,
                         reason=truncate(detail, 200),
                         signed=bool(result.get("signed_today")),
                         lottery_done=False, prize="")


def build_login_lost_payload(login_state, detail, run_info=None, now=None):
    now = now or now_local()
    if login_state == "security_check":
        reason = "安全验证 / 访问异常"
        hint = "已在自动流程中中断，请在飞牛「Chrome 浏览器」打开 https://juejin.cn 手动完成验证后重试"
    else:
        reason = "未登录掘金账号"
        hint = "请在飞牛「Chrome 浏览器」打开 https://juejin.cn 重新登录，或在管理界面「设置 → 登录态」导入从本机浏览器导出的掘金 Cookie"
    message = f"掘金登录已丢失（{reason}）：{hint}。"
    if run_info and run_info.get("log_hint"):
        message += f"时间 {now.strftime('%Y-%m-%d %H:%M:%S')}，详情见 NAS 日志"
    return _base_payload("login_lost", "error", message, now,
                         login_state=login_state or "not_logged_in",
                         reason=reason, hint=hint, detail=truncate(detail or "", 300))


def build_unreachable_payload(kind, title, detail, now=None):
    now = now or now_local()
    message = f"掘金签到抽奖无法访问：{title}（{truncate(detail or '未知错误', 160)}）。时间 {now.strftime('%Y-%m-%d %H:%M:%S')}，详情见 NAS 日志"
    return _base_payload("unreachable", "error", message, now,
                         kind=kind or "unknown", title=title or "未知目标", detail=truncate(detail or "", 300))


def build_heartbeat_payload(cfg, state, now=None, uptime_s=None):
    now = now or now_local()
    lr = (state.data.get("last_run") or {}) if state is not None else {}
    hb = (state.data.get("heartbeat") or {}) if state is not None else {}
    last_txt = f"，最近运行 {lr.get('time')}（{STATUS_TEXT.get(lr.get('status') or '', lr.get('status') or '未知状态')}）" if lr.get("time") else ""
    message = f"掘金签到抽奖器心跳：运行正常（{APP_NAME} {APP_VERSION}，主机 {socket.gethostname()}）{last_txt}"
    extra = {
        "version": APP_VERSION,
        "heartbeat": True,
        "interval_min": max(1, cfg.int("HEARTBEAT_INTERVAL_MIN", 30)) if cfg is not None else 30,
        "last_run_status": lr.get("status") or "",
        "last_run_time": lr.get("time") or "",
        "beat_count": int(hb.get("count") or 0) + 1,
    }
    if uptime_s is not None:
        extra["uptime_s"] = round(float(uptime_s), 1)
    return _base_payload("heartbeat", "info", message, now, **extra)


def build_test_payload(event="test", now=None):
    now = now or now_local()
    if event in ("run_success", "run_failed", "login_lost", "unreachable", "heartbeat"):
        message = f"【测试】掘金签到抽奖「{event_label(event)}」通知（模拟消息，不是真实运行结果）"
        return _base_payload(event, "info", message, now, test=True)
    return _base_payload("test", "info", "掘金签到抽奖器 Webhook 测试消息（不是真实运行结果）", now, test=True)


def post_webhook(cfg, payload, log, url=None, channel="统一"):
    url = (url if url is not None else cfg.get("WEBHOOK_URL") or "").strip()
    if not url:
        log("未配置 Webhook 接收 URL，跳过 Webhook Hub 通知", "WARN")
        return False
    if not url.lower().startswith(("http://", "https://")):
        log("Webhook 接收 URL 不是合法的 http(s) 地址，跳过通知", "WARN")
        return False
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": f"{APP_NAME}/{APP_VERSION}"},
    )
    timeout = max(3, cfg.int("WEBHOOK_TIMEOUT", 10))
    try:
        with _HTTP_OPENER.open(req, timeout=timeout) as resp:
            resp.read()
            ok = 200 <= resp.status < 300
            log(f"Webhook Hub {channel}渠道通知{'成功' if ok else '失败'}（{event_label(payload.get('event'))}，HTTP {resp.status}，{mask_secret(url)}）")
            return ok
    except Exception as exc:  # noqa: BLE001
        log(f"Webhook Hub {channel}渠道通知失败（{event_label(payload.get('event'))}，{mask_secret(url)}）: {exc}", "WARN")
        return False


def _event_switch_on(cfg, key, default=True):
    if not key:
        return False
    if key not in cfg:
        return default
    return cfg.bool(key)


def notify_targets(cfg, event, is_test=False):
    targets = []
    unified = (cfg.get("WEBHOOK_URL") or "").strip()
    special = (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip()
    key = EVENT_SWITCH_KEYS.get(event)
    skey = SPECIAL_EVENT_SWITCH_KEYS.get(event)
    if is_test:
        if unified:
            targets.append(("统一", unified))
        if special and skey is not None:
            targets.append(("特殊", special))
        return targets
    if unified and (event == "heartbeat" or key is None or _event_switch_on(cfg, key)):
        targets.append(("统一", unified))
    if special and skey is not None and _event_switch_on(cfg, skey):
        targets.append(("特殊", special))
    return targets


def record_notification(state, payload, ok, note="", channel=""):
    if state is None:
        return
    event = payload.get("event") or "unknown"
    rec = {
        "time": iso_local(),
        "ts": time.time(),
        "event": event,
        "label": event_label(event),
        "level": payload.get("level") or "info",
        "message": truncate(payload.get("message") or "", 600),
        "ok": bool(ok),
        "note": note or "",
        "channel": channel or "",
        "test": bool(payload.get("test")),
    }
    bucket = state.data.setdefault("notifications", [])
    bucket.insert(0, rec)
    del bucket[100:]
    state.save()


def deliver_notification(cfg, state, payload, log, force=False, note="已发送", cooldown_key=None, cooldown=True):
    event = payload.get("event") or "unknown"
    is_test = bool(payload.get("test"))
    targets = notify_targets(cfg, event, is_test=is_test)
    if not is_test and event not in ("test", "heartbeat"):
        unified_on = _event_switch_on(cfg, EVENT_SWITCH_KEYS.get(event, ""))
        special_on = bool((cfg.get("WEBHOOK_SPECIAL_URL") or "").strip() and SPECIAL_EVENT_SWITCH_KEYS.get(event) and _event_switch_on(cfg, SPECIAL_EVENT_SWITCH_KEYS[event]))
        if not unified_on and not special_on:
            log(f"事件「{event_label(event)}」的通知开关均已关闭，仅写本地记录")
            record_notification(state, payload, False, note="该事件通知开关已关闭，未发送")
            return False
    if not targets:
        if not (cfg.get("WEBHOOK_URL") or "").strip() and not (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip():
            log("未配置 Webhook 接收 URL：通知只写本地日志（可在界面「通知」页或 juejin-claimer.env 配置）", "WARN")
            record_notification(state, payload, False, note="未配置 Webhook 接收 URL，未发送")
        else:
            log(f"事件「{event_label(event)}」没有可用的通知渠道，仅写本地记录", "WARN")
            record_notification(state, payload, False, note="没有可用的通知渠道，未发送")
        return False
    now_ts = time.time()
    if cooldown and not is_test and event != "heartbeat":
        sig = (cooldown_key or event + ":" + str(payload.get("message") or "")[:120])[:200]
        s = f"{event}:{sig}"
        cooldown_sec = max(0, cfg.int("NOTIFY_COOLDOWN_HOURS", 6)) * 3600
        last = float((state.data.get("notify") or {}).get(s) or 0)
        if not force and cooldown_sec and now_ts - last < cooldown_sec:
            log(f"事件「{event_label(event)}」{int((now_ts - last) // 60)} 分钟前已通知过，冷却期内不再重复推送")
            record_notification(state, payload, False, note="仍在通知冷却期内，未重复推送")
            return False
        ck = s
    else:
        ck = None
    any_ok = False
    for channel, url in targets:
        ok = post_webhook(cfg, payload, log, url=url, channel=channel)
        record_notification(state, payload, ok, note=(f"{note}（{channel}渠道）" if ok else f"发送失败（{channel}渠道）"), channel=channel)
        any_ok = any_ok or ok
    if any_ok and ck:
        bucket = state.data.setdefault("notify", {})
        bucket[ck] = now_ts
        if len(bucket) > 100:
            for k in sorted(bucket, key=lambda k: bucket[k])[:-100]:
                bucket.pop(k, None)
    return any_ok


def clear_alert_cooldowns(state):
    bucket = state.data.get("notify") or {}
    for k in list(bucket):
        if k.startswith(("login_lost:", "unreachable:")):
            bucket.pop(k, None)


def maybe_send_heartbeat(cfg, state, log, runner=None, force=False):
    if not force:
        if not _event_switch_on(cfg, "HEARTBEAT_ENABLED"):
            return False
        if not (cfg.get("WEBHOOK_URL") or "").strip():
            return False
    interval = max(1, cfg.int("HEARTBEAT_INTERVAL_MIN", 30)) * 60
    hb = state.data.setdefault("heartbeat", {})
    now_ts = time.time()
    last = float(hb.get("last_sent_ts") or 0)
    if not force and last and now_ts - last < interval - 5:
        return False
    uptime = (now_ts - runner.started_at) if runner is not None else None
    payload = build_heartbeat_payload(cfg, state, uptime_s=uptime)
    targets = notify_targets(cfg, "heartbeat")
    any_ok = False
    for channel, url in targets:
        ok = post_webhook(cfg, payload, log, url=url, channel=channel)
        any_ok = any_ok or ok
    hb["last_attempt_ts"] = now_ts
    hb["last_attempt"] = iso_local()
    hb["last_sent_ts"] = now_ts if any_ok else last
    if any_ok:
        hb["last_ok"] = iso_local()
        hb["last_error"] = ""
        hb["count"] = int(hb.get("count") or 0) + 1
    else:
        hb["last_error"] = "发送失败（Webhook Hub 不可达或返回错误）"
    hb["interval_min"] = max(1, cfg.int("HEARTBEAT_INTERVAL_MIN", 30))
    state.save()
    return any_ok


# ---------------------------------------------------------------------------
# 运行协调器 / 调度
# ---------------------------------------------------------------------------
class Runner:
    def __init__(self, cfg, log):
        self.cfg = cfg
        self.log = log
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.pending = None
        self.running = False
        self.started_at = time.time()

    def trigger_run(self, trigger="manual", dry_run=False):
        with self.lock:
            if self.running or self.pending:
                return False
            self.pending = {"trigger": trigger, "dry_run": bool(dry_run), "requested_at": time.time()}
        self.wake.set()
        return True

    def pop_pending(self):
        with self.lock:
            p = self.pending
            self.pending = None
            if p is not None:
                self.running = True
            return p

    def finish_run(self):
        with self.lock:
            self.running = False

    def status(self):
        with self.lock:
            if self.running:
                return "running"
            if self.pending:
                return "queued"
            return "idle"


def normalize_run_times(value):
    """解析 'HH:MM,HH:MM'，返回 (合法列表, 错误列表)。"""
    out, bad = [], []
    parts = re.split(r"[,，\s]+", str(value or "").strip())
    for part in parts:
        if not part:
            continue
        m = re.match(r"^(\d{1,2}):(\d{2})$", part)
        if not m:
            bad.append(part)
            continue
        h, mi = int(m.group(1)), int(m.group(2))
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            bad.append(part)
            continue
        txt = f"{h:02d}:{mi:02d}"
        if txt not in out:
            out.append(txt)
    out.sort()
    if len(out) > 12:
        bad.extend(out[12:])
        out = out[:12]
    return out, bad


def _jitter_seconds(cfg, state, key):
    """同一日期+时刻的随机延迟保持稳定（写入 state.schedule.jitter）。"""
    jitter_min = max(0, cfg.int("RUN_JITTER_MIN", 20))
    if jitter_min <= 0:
        return 0
    bucket = state.data.setdefault("schedule", {}).setdefault("jitter", {})
    if key not in bucket:
        bucket[key] = random.randint(0, jitter_min * 60)
        # 清理旧 key
        if len(bucket) > 40:
            for k in sorted(bucket):
                bucket.pop(k, None)
        state.save()
    try:
        return int(bucket.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def upcoming_runs(cfg, state, now=None, count=5):
    """返回接下来 count 次计划运行 [{ts, text, base}]，含随机延迟。"""
    now = now or now_local()
    times, _ = normalize_run_times(cfg.get("RUN_TIMES") or DEFAULTS["RUN_TIMES"])
    out = []
    for day_offset in range(0, 8):
        base_date = (now + timedelta(days=day_offset)).date()
        for hm in times:
            h, mi = map(int, hm.split(":"))
            base_dt = datetime.combine(base_date, datetime.min.time()).replace(hour=h, minute=mi)
            key = base_date.strftime("%Y-%m-%d") + " " + hm
            ts = base_dt.timestamp() + _jitter_seconds(cfg, state, key)
            if ts <= now.timestamp() + 1:
                continue
            out.append({"ts": ts, "text": iso_local(ts), "base": base_dt.strftime("%Y-%m-%d %H:%M")})
        if len(out) >= count * 2:
            break
    out.sort(key=lambda x: x["ts"])
    return out[:count]


def next_scheduled_run(cfg, state, now=None):
    runs = upcoming_runs(cfg, state, now, 1)
    return runs[0] if runs else None


def due_scheduled_run(cfg, state, now=None):
    """返回当前已到点且尚未触发过的最近一次计划（含随机延迟，支持当日补跑）。

    `upcoming_runs` 只返回未来计划，不能直接用于判断“到点”；这里按今天（含昨天跨午夜的
    随机延迟）计算已到点计划，并用 state.schedule.last_triggered_key 保证同一计划只触发一次。
    """
    now = now or now_local()
    times, _ = normalize_run_times(cfg.get("RUN_TIMES") or DEFAULTS["RUN_TIMES"])
    if not times:
        return None
    sched = state.data.setdefault("schedule", {})
    last_key = str(sched.get("last_triggered_key") or "")
    today = now.date()
    start_ts = datetime.combine(today, datetime.min.time()).timestamp()
    now_ts = now.timestamp()
    due = []
    for day_offset in (-1, 0):
        base_date = today + timedelta(days=day_offset)
        for hm in times:
            h, mi = map(int, hm.split(":"))
            base_dt = datetime.combine(base_date, datetime.min.time()).replace(hour=h, minute=mi)
            key = base_date.strftime("%Y-%m-%d") + " " + hm
            if key <= last_key:
                continue
            ts = base_dt.timestamp() + _jitter_seconds(cfg, state, key)
            # 只补跑“实际执行时刻”落在今天（或今天尚未到点）的计划，避免重启后补跑昨天更早的旧计划
            if ts < start_ts and day_offset < 0:
                continue
            if ts <= now_ts:
                due.append({"ts": ts, "text": iso_local(ts), "base": base_dt.strftime("%Y-%m-%d %H:%M"), "key": key})
    if not due:
        return None
    due.sort(key=lambda r: r["ts"])
    return due[-1]


# ---------------------------------------------------------------------------
# 核心流程：登录探测 / Cookie 导入 / 签到 + 免费抽奖
# ---------------------------------------------------------------------------
def _new_page(log, tab_sink=None):
    tab = cdp_new_tab("about:blank")
    if tab_sink is not None:
        tab_sink.append(tab)
    return Page(tab, log)


def probe_login(cfg, log, page=None, close_tab=True):
    """探测 CDP 与掘金登录态；返回 {state, detail, time, ts, signed_today}。"""
    result = {"state": "unreachable", "detail": "", "time": iso_local(), "ts": time.time(), "signed_today": None}
    try:
        cdp_version(timeout=6)
    except Exception as exc:  # noqa: BLE001
        result["detail"] = f"无法连接飞牛「Chrome 浏览器」CDP 网关 {cdp_base()}：{exc}"
        return result
    tab = None
    p = page
    try:
        if p is None:
            tab = cdp_new_tab("about:blank")
            p = Page(tab, log)
        p.goto(SIGNIN_URL, timeout=28)
        time.sleep(1.5)
        p.dismiss()
        probe = p.probe()
        info = classify_probe(probe)
        result.update(state=info["state"], detail=info["detail"], signed_today=info.get("signed_today"))
    except Exception as exc:  # noqa: BLE001
        result["state"] = "unreachable"
        result["detail"] = f"打开掘金页面失败：{exc}"
    finally:
        if p is not None and page is None:
            p.close()
        if close_tab and tab is not None:
            cdp_close_tab(tab.get("id"), log)
    return result


def import_cookies(cfg, state, log, cookies):
    """把导出的掘金 Cookie 经 CDP 写入飞牛 Chrome 浏览器，并验证登录态（不落盘、不打印值）。"""
    if not isinstance(cookies, list) or not cookies:
        raise ValueError("Cookie 列表为空")
    if len(cookies) > 300:
        raise ValueError("Cookie 数量过多（最多 300 个）")
    try:
        cdp_version(timeout=6)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "state": "unreachable", "detail": f"无法连接飞牛 Chrome 浏览器 CDP 网关：{exc}", "accepted": 0, "skipped": 0, "failed": 0}
    tab = cdp_new_tab("about:blank")
    page = Page(tab, log)
    accepted = skipped = failed = 0
    try:
        page.cdp.call("Network.enable", timeout=10)
        page.goto(HOME_URL, timeout=25)
        for c in cookies:
            if not isinstance(c, dict):
                skipped += 1
                continue
            name = str(c.get("name") or "").strip()
            value = str(c.get("value") or "")
            if not name or value == "":
                skipped += 1
                continue
            domain = str(c.get("domain") or ".juejin.cn").strip() or ".juejin.cn"
            if domain.startswith("."):
                bare = domain[1:]
            else:
                bare = domain
            if bare != "juejin.cn" and not bare.endswith(".juejin.cn"):
                skipped += 1
                continue
            params = {
                "name": name,
                "value": value,
                "domain": domain,
                "path": str(c.get("path") or "/"),
                "secure": bool(c.get("secure", True)),
                "httpOnly": bool(c.get("httpOnly", False)),
            }
            same = str(c.get("sameSite") or "").strip().lower()
            if same in ("lax", "strict", "none"):
                params["sameSite"] = same.capitalize()
            exp = c.get("expires", c.get("expirationDate"))
            try:
                if exp is not None and float(exp) > 0:
                    params["expires"] = float(exp)
            except (TypeError, ValueError):
                pass
            try:
                r = page.cdp.call("Network.setCookie", params, timeout=10)
                if r.get("success") is False:
                    failed += 1
                else:
                    accepted += 1
            except Exception:  # noqa: BLE001
                failed += 1
        log(f"已写入掘金 Cookie：成功 {accepted} 个，跳过 {skipped} 个，失败 {failed} 个")
        login = probe_login(cfg, log, page=page, close_tab=False)
    finally:
        page.close()
        cdp_close_tab(tab.get("id"), log)
    login["accepted"] = accepted
    login["skipped"] = skipped
    login["failed"] = failed
    login["ok"] = login.get("state") == "logged_in"
    state.data["login"] = mask_login_view(login)
    state.save()
    return login


def _finish_result(cfg, state, log, journal, result, notify=True):
    result["duration_s"] = round(time.time() - float(result.get("started_ts") or time.time()), 1)
    result.pop("started_ts", None)
    status = result.get("status") or "failed"
    message = result.get("message") or ""
    journal.finish(status, message)
    slim = dict(result)
    state.data["last_run"] = slim
    hist = state.data.setdefault("history", [])
    hist.insert(0, slim)
    keep = max(20, cfg.int("KEEP_LAST_RUNS", 200))
    del hist[keep:]
    if result.get("login_state") and result.get("login_state") in ("logged_in", "not_logged_in", "security_check"):
        state.data["login"] = {
            "state": result["login_state"],
            "detail": result.get("login_detail") or "",
            "time": result.get("time") or iso_local(),
            "ts": result.get("ts") or time.time(),
            "signed_today": result.get("signed_today"),
        }
    def _with_run(payload):
        if result.get("id"):
            payload["run_id"] = result.get("id")
            payload["journal_id"] = result.get("journal_id") or result.get("id")
        return payload

    now_ts = time.time()
    if status == "success":
        clear_alert_cooldowns(state)
        state.data["retry"] = {}
        if notify:
            deliver_notification(cfg, state, _with_run(build_success_payload(result)), log)
    elif status == "login_lost":
        state.data["retry"] = {}
        if notify:
            payload = _with_run(build_login_lost_payload(result.get("login_state"), message, {"log_hint": log_file_path()}))
            deliver_notification(cfg, state, payload, log, cooldown_key="login_lost:" + str(result.get("login_state")))
    elif status == "unreachable":
        state.data["retry"] = _schedule_retry(cfg, state, result, now_ts)
        if notify:
            payload = _with_run(build_unreachable_payload(result.get("kind") or "cdp", result.get("title") or "Chrome 浏览器 CDP 网关", message))
            deliver_notification(cfg, state, payload, log, cooldown_key="unreachable:" + str(result.get("kind") or "cdp"))
    else:
        state.data["retry"] = _schedule_retry(cfg, state, result, now_ts)
        if notify:
            deliver_notification(cfg, state, _with_run(build_failure_payload(result)), log, cooldown_key=status + ":" + truncate(message, 120))
    state.save()
    log(f"本轮结束：{STATUS_TEXT.get(status, status)} — {message}")
    return result


def _schedule_retry(cfg, state, result, now_ts):
    trigger = result.get("trigger") or "manual"
    if trigger == "manual" or result.get("dry_run"):
        return {}
    retry = dict(state.data.get("retry") or {})
    attempts = int(retry.get("attempt") or 0)
    max_retries = max(0, cfg.int("MAX_RETRIES", 2))
    if attempts >= max_retries:
        return {}
    cooldown = max(5, cfg.int("RETRY_COOLDOWN_MIN", 30)) * 60
    return {"at": now_ts + cooldown, "attempt": attempts + 1, "time": iso_local(now_ts + cooldown)}


def run_once(cfg, state, log, trigger="manual", dry_run=False, data_dir=None):
    """执行一轮：检查登录 → 签到（如未签）→ 抽奖页只点免费抽奖 → 确认结果。"""
    data_dir = data_dir or DATA_DIR
    run_id = now_local().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    journal = Journal(data_dir, run_id, trigger=trigger, log=log)
    started_ts = time.time()
    result = {
        "id": run_id, "time": iso_local(), "ts": started_ts, "started_ts": started_ts, "trigger": trigger,
        "dry_run": bool(dry_run), "status": "failed", "message": "",
        "signed_today": None, "signed_now": False, "sign_gain": None,
        "lottery_done": False, "already_drawn": False, "prize": "",
        "free_count": None, "ore_before": None, "ore_after": None,
        "login_state": "", "login_detail": "", "journal_id": run_id, "url": "",
    }
    if dry_run or cfg.bool("DRY_RUN", False):
        result["dry_run"] = True
    log(f"开始执行（触发：{trigger}，run_id={run_id}，dry_run={result['dry_run']}）", "INFO")
    tab = None
    page = None
    try:
        try:
            cdp_version(timeout=6)
        except Exception as exc:  # noqa: BLE001
            result.update(status="unreachable", kind="cdp", title="飞牛 Chrome 浏览器 CDP 网关",
                          message=f"无法连接 CDP 网关 {cdp_base()}：{exc}", login_state="")
            journal.add("连接 Chrome 浏览器失败", msg=result["message"], level="error")
            return _finish_result(cfg, state, log, journal, result)
        tab = cdp_new_tab("about:blank")
        page = Page(tab, log)

        # 1. 签到页
        page.goto(SIGNIN_URL, timeout=30)
        time.sleep(1.2)
        page.dismiss()
        journal.add("打开掘金签到页", msg="页面加载完成", page=page, url=SIGNIN_URL)
        probe = page.probe()
        info = classify_probe(probe)
        result["login_state"] = info["state"]
        result["login_detail"] = info["detail"]
        result["signed_today"] = info.get("signed_today")
        result["ore_before"] = info.get("point")
        result["free_count"] = info.get("free_count")
        journal.add("检查登录与签到状态", msg=info["detail"], page=page)
        if info["state"] == "unreachable":
            result.update(status="unreachable", kind="page", title="掘金页面", message=info["detail"])
            return _finish_result(cfg, state, log, journal, result)
        if info["state"] == "security_check":
            result.update(status="login_lost", message=info["detail"])
            return _finish_result(cfg, state, log, journal, result)
        if info["state"] != "logged_in":
            result.update(status="login_lost", message=info["detail"] or "未登录掘金账号")
            return _finish_result(cfg, state, log, journal, result)

        if result["dry_run"]:
            result.update(status="dry_run", message=f"试运行：{info['detail']}，未点击签到或抽奖")
            return _finish_result(cfg, state, log, journal, result, notify=False)

        # 2. 签到（今日未签时）
        if info.get("signed_today") is True:
            result["signed_today"] = True
            journal.add("今日已签到", msg="无需重复签到", page=page)
        elif info.get("has_signedin_btn"):
            result["signed_today"] = True
            journal.add("今日已签到", msg="页面显示已签到按钮", page=page)
        else:
            btn = page.find_sign_button()
            if not btn.get("ok"):
                if btn.get("signed"):
                    result["signed_today"] = True
                    journal.add("今日已签到", msg="页面显示已签到", page=page)
                else:
                    result.update(status="failed", message="未找到「立即签到」按钮，页面可能改版或触发风控")
                    journal.add("未找到签到按钮", msg="页面没有 button.signin 或「立即签到」", level="error", page=page)
                    # 签到失败仍尝试进入抽奖页？不，直接失败并由重试冷却再试
                    return _finish_result(cfg, state, log, journal, result)
            else:
                if btn.get("disabled"):
                    result.update(status="failed", message="签到按钮处于不可点击状态（可能未登录或被风控）")
                    journal.add("签到按钮不可点击", msg=str(btn), level="error", page=page)
                    return _finish_result(cfg, state, log, journal, result)
                jb = journal.add("准备点击签到", msg=f"按钮「{btn.get('text')}」", page=page)
                page.click_at(btn.get("x"), btn.get("y"))
                journal.add("点击立即签到", msg=f"坐标 ({btn.get('x')}, {btn.get('y')}) 按钮「{btn.get('text')}」",
                            click={"x": btn.get("x"), "y": btn.get("y"), "text": btn.get("text") or ""}, page=page)
                signed = False
                deadline = time.time() + 12
                while time.time() < deadline:
                    time.sleep(0.9)
                    page.dismiss()
                    probe2 = page.probe()
                    info2 = classify_probe(probe2)
                    if info2.get("signed_today") is True or probe2.get("hasSignedinBtn"):
                        signed = True
                        break
                if signed:
                    result["signed_now"] = True
                    result["signed_today"] = True
                    # 签到奖励增量：签到后矿石 - 签到前矿石
                    p2 = page.probe().get("point")
                    if isinstance(p2, int) and isinstance(result.get("ore_before"), int):
                        result["sign_gain"] = max(0, p2 - result["ore_before"])
                    journal.add("签到成功", msg="今日签到已完成", page=page)
                else:
                    snap = page.snapshot()
                    msg = "点击签到后未确认成功（页面未显示已签到，可能需手动验证）"
                    result.update(status="failed", message=msg)
                    journal.add("签到未确认成功", msg=truncate(snap.get("text") or "", 200), level="error", page=page)
                    return _finish_result(cfg, state, log, journal, result)

        # 3. 幸运抽奖页
        page.goto(LOTTERY_URL, timeout=30)
        page.dismiss()
        st = {}
        deadline = time.time() + 20
        while time.time() < deadline:
            time.sleep(0.8)
            page.dismiss()
            st = page.lottery_state()
            if st.get("accessError"):
                break
            if st.get("hasTurntable") or st.get("freeCount") is not None or st.get("alreadyDrawnHint"):
                # 再给页面一点渲染时间，避免按钮还没绑事件
                time.sleep(1.2)
                page.dismiss()
                st = page.lottery_state()
                break
        result["url"] = st.get("href") or LOTTERY_URL
        if st.get("accessError") or st.get("captchaHint"):
            result.update(status="login_lost", login_state="security_check", message="抽奖页出现访问异常/安全验证，已中断且未点击抽奖")
            journal.add("抽奖页触发安全验证", msg=truncate(st.get("text") or "", 200), level="error", page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)
        # 页面文本没解析到免费次数时，用页面内接口兜底
        if st.get("freeCount") is None:
            cfg_raw = page.fetch_text(API_LOTTERY_CONFIG)
            cj = parse_api_json(cfg_raw)
            if cj and cj.get("err_no") == 0 and isinstance(cj.get("data"), dict) and isinstance(cj["data"].get("free_count"), int):
                st["freeCount"] = cj["data"]["free_count"]
        if isinstance(st.get("freeCount"), int):
            result["free_count"] = st["freeCount"]
        decision = choose_draw_target(st)
        item_brief = "；".join(f"{it.get('id') or it.get('cls')[:24]}:{it.get('text') or ''}(free={it.get('hasFree')})" for it in (st.get("items") or [])[:6])
        journal.add("检查幸运抽奖页", msg=f"免费次数={st.get('freeCount')}；判定={decision.get('action')}（{decision.get('reason')}）；控件：{item_brief or '无'}",
                    page=page, url=result["url"])
        if decision["action"] == "already":
            result.update(status="success", already_drawn=True, lottery_done=False,
                          message=f"签到完成；{decision['reason']}")
            # 读最终矿石
            result["ore_after"] = parse_point_text(page.fetch_text(API_POINT)) or result.get("ore_before")
            journal.add("今日无需抽奖", msg=decision["reason"], page=page)
            return _finish_result(cfg, state, log, journal, result)
        if decision["action"] != "draw":
            result.update(status="failed", message=f"未找到免费抽奖按钮（{decision.get('reason')}），未点击任何付费抽奖")
            journal.add("未找到免费抽奖入口", msg=decision.get("reason") or "", level="error", page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)

        # 4. 点击免费抽奖并捕获结果
        target = decision.get("target") or {}
        page.eval_js(JS_INSTALL_HOOK)
        prep = page.prepare_target(target)
        if not prep.get("ok"):
            prep = {"ok": True, "x": target.get("x"), "y": target.get("y"), "text": target.get("text") or "", "disabled": False}
        if prep.get("disabled"):
            result.update(status="failed", message="免费抽奖按钮处于不可点击状态")
            journal.add("免费抽奖按钮不可点击", msg=str(prep), level="error", page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)
        cx, cy = prep.get("x"), prep.get("y")
        journal.add("准备点击免费抽奖", msg=f"目标「{target.get('text') or target.get('id') or target.get('cls')}」；{decision.get('reason')}", page=page, url=result["url"])
        page.click_at(cx, cy)
        journal.add("点击免费抽奖", msg=f"坐标 ({cx}, {cy}) 文字「{prep.get('text') or target.get('text') or ''}」",
                    click={"x": cx, "y": cy, "text": prep.get("text") or target.get("text") or ""}, page=page, url=result["url"])
        parsed = None
        modal_hint = ""
        deadline = time.time() + 22
        while time.time() < deadline:
            time.sleep(0.8)
            try:
                captured = _load_json(page.eval_js(JS_GET_CAPTURED), [])
            except Exception:  # noqa: BLE001
                captured = []
            parsed = pick_draw_capture(captured)
            if parsed:
                break
            mi = _load_json(page.eval_js(JS_MODAL_INFO), {})
            if mi.get("accessError") or mi.get("captchaHint"):
                result.update(status="login_lost", login_state="security_check", message="抽奖过程中出现访问异常/安全验证")
                journal.add("抽奖过程触发安全验证", msg=str(mi.get("hint") or "")[:120], level="error", page=page, url=result["url"])
                return _finish_result(cfg, state, log, journal, result)
            if mi.get("hint"):
                modal_hint = mi.get("hint") or ""
                # 有“恭喜抽中”提示但没抓到接口响应时，再等一小会儿，随后用页面文本兜底
                if time.time() > deadline - 12:
                    break
        if parsed and parsed.get("ok"):
            prize = parsed.get("prize") or modal_hint or "未知奖品"
            result.update(lottery_done=True, prize=prize, status="success")
            journal.add("抽奖成功", msg=f"获得：{prize}", page=page, url=result["url"])
            # 点“收下奖励”（如有）
            try:
                claim = _load_json(page.eval_js(JS_FIND_CLAIM_BTN), {})
            except Exception:  # noqa: BLE001
                claim = {}
            if claim.get("ok"):
                page.click_at(claim.get("x"), claim.get("y"))
                time.sleep(0.8)
                journal.add("收下奖励", msg=f"按钮「{claim.get('text')}」", click={"x": claim.get("x"), "y": claim.get("y"), "text": claim.get("text") or ""}, page=page, url=result["url"])
            result["ore_after"] = parse_point_text(page.fetch_text(API_POINT))
            if result.get("ore_after") is None:
                result["ore_after"] = result.get("ore_before")
            result["message"] = f"今日签到完成；免费抽奖获得「{prize}」"
            return _finish_result(cfg, state, log, journal, result)
        if parsed and parsed.get("already"):
            result.update(status="success", already_drawn=True, lottery_done=False, message=f"免费抽奖次数已用完：{parsed.get('err_msg') or '今日已抽'}")
            journal.add("免费抽奖次数已用完", msg=str(parsed.get("err_msg") or ""), page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)
        if parsed and parsed.get("login_lost"):
            result.update(status="login_lost", login_state="not_logged_in", message=f"抽奖接口提示未登录：{parsed.get('err_msg')}")
            journal.add("抽奖接口提示登录失效", msg=str(parsed.get("err_msg") or ""), level="error", page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)
        if parsed:
            result.update(status="failed", message=f"抽奖接口返回失败：{parsed.get('err_msg') or parsed.get('err_no')}")
            journal.add("抽奖接口返回失败", msg=str(parsed), level="error", page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)
        if modal_hint:
            # 没抓到接口响应但页面出现“恭喜抽中”字样：记录为成功并从提示提取奖品
            prize = re.sub(r"^恭喜(抽中|获得)?\s*", "", modal_hint).strip() or modal_hint
            result.update(lottery_done=True, prize=prize, status="success",
                          message=f"今日签到完成；抽奖页面提示获得「{prize}」（未捕获到接口响应）")
            journal.add("抽奖成功（页面提示）", msg=modal_hint, page=page, url=result["url"])
            return _finish_result(cfg, state, log, journal, result)
        result.update(status="failed", message="点击免费抽奖后未捕获到 lottery/draw 响应，也未出现中奖提示")
        journal.add("未确认抽奖结果", msg="等待超时：未捕获到 lottery/draw 响应", level="error", page=page, url=result["url"])
        return _finish_result(cfg, state, log, journal, result)
    except Exception as exc:  # noqa: BLE001
        log(f"执行异常：{exc}\n{traceback.format_exc()}", "ERROR")
        result.update(status="failed", message=f"执行异常：{exc}")
        try:
            journal.add("执行异常", msg=str(exc), level="error", page=page)
        except Exception:  # noqa: BLE001
            pass
        return _finish_result(cfg, state, log, journal, result)
    finally:
        try:
            if page is not None:
                page.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if tab is not None:
                cdp_close_tab(tab.get("id"), log)
        except Exception:  # noqa: BLE001
            pass
        try:
            prune_journals(cfg, data_dir=data_dir)
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# 守护进程 / 入口
# ---------------------------------------------------------------------------
def daemon_loop(module, cfg, state, log, runner, stop_event=None):
    runner.state = state
    try:
        import juejin_claimer_web as web
        servers = web.start_servers(module, cfg, log, runner)
    except Exception as exc:  # noqa: BLE001
        log(f"Web 管理界面启动失败（不影响定时任务）: {exc}", "WARN")
        servers = None
    last_maint = 0.0
    log(f"守护进程启动：{APP_NAME} {APP_VERSION}，数据目录 {DATA_DIR}，CDP {cdp_base()}", "INFO")
    while not (stop_event and stop_event.is_set()):
        try:
            # 1) 处理手动 / 排队任务
            pending = runner.pop_pending()
            if pending is not None:
                try:
                    run_once(cfg, state, log, trigger=pending.get("trigger") or "manual", dry_run=bool(pending.get("dry_run")))
                finally:
                    runner.finish_run()
                continue
            # 2) 定时任务：检查已到点且未触发过的计划（含随机延迟），触发成功后记为已消费
            now_ts = time.time()
            due = due_scheduled_run(cfg, state, now=now_local())
            if due is not None:
                if runner.trigger_run(trigger="scheduled"):
                    state.data.setdefault("schedule", {})["last_triggered_key"] = str(due.get("key") or due.get("base") or "")
                    state.save()
                    log(f"定时任务已触发：计划 {due.get('base')}（随机延迟后 {due.get('text')}）", "INFO")
            # 3) 失败重试
            retry = state.data.get("retry") or {}
            if retry and now_ts >= float(retry.get("at") or 0):
                if runner.trigger_run(trigger="retry"):
                    state.data["retry"] = {}
                    state.save()
            # 4) 心跳
            maybe_send_heartbeat(cfg, state, log, runner)
            # 5) 日志切割（每分钟检查一次）
            if now_ts - last_maint > 60:
                last_maint = now_ts
                log_maintenance(cfg, log)
        except Exception as exc:  # noqa: BLE001
            log(f"守护进程循环异常（继续运行）: {exc}", "ERROR")
        time.sleep(1.0)
    if servers is not None:
        try:
            servers.shutdown_all()
        except Exception:  # noqa: BLE001
            pass
    log("守护进程已退出", "INFO")


def build_arg_parser():
    ap = argparse.ArgumentParser(
        prog=APP_NAME,
        description=f"{APP_TITLE}（{APP_NAME} {APP_VERSION}）：通过飞牛 Chrome 浏览器页面完成掘金每日签到与签到后免费抽奖。非掘金官方工具，仅供个人学习研究。",
        epilog="免责声明：自动签到/抽奖可能违反平台规则并带来账号受限风险，请自行评估并优先手动操作。",
    )
    ap.add_argument("--daemon", action="store_true", help="启动守护进程（定时任务 + 管理界面）")
    ap.add_argument("--web", action="store_true", help="仅启动管理界面预览（不运行定时任务）")
    ap.add_argument("--web-host", default="", help="--web 预览时监听地址（默认 127.0.0.1）")
    ap.add_argument("--web-port", type=int, default=0, help="--web 预览时监听端口（默认 39394）")
    ap.add_argument("--run-once", action="store_true", help="立即执行一次签到 + 免费抽奖")
    ap.add_argument("--dry-run", action="store_true", help="只检查登录与状态，不点击签到/抽奖")
    ap.add_argument("--probe", action="store_true", help="只探测 CDP 与掘金登录态")
    ap.add_argument("--data-dir", default="", help="数据目录（默认环境变量 JUEJIN_CLAIMER_DATA_DIR / TRIM_PKGVAR / 项目 data）")
    ap.add_argument("--test-webhook", nargs="?", const="test", default="", help="发送测试 Webhook 通知（可指定事件）")
    ap.add_argument("--heartbeat", action="store_true", help="立即发送一次心跳")
    ap.add_argument("--version", action="store_true", help="显示版本")
    return ap


def main(argv=None):
    global DATA_DIR
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    if args.data_dir:
        DATA_DIR = resolve_data_dir(args.data_dir)
    else:
        DATA_DIR = resolve_data_dir()
    os.makedirs(DATA_DIR, exist_ok=True)
    cfg = Config(env_file_path(DATA_DIR))
    configure_cdp(cfg)
    state = State(state_file_path(DATA_DIR))
    log = Logger(log_file_path(DATA_DIR))

    if args.probe:
        res = probe_login(cfg, log)
        state.data["login"] = mask_login_view(res)
        state.save()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("state") in ("logged_in", "not_logged_in", "security_check") else 2
    if args.test_webhook:
        event = args.test_webhook or "test"
        ok = deliver_notification(cfg, state, build_test_payload(event), log, force=True, cooldown=False)
        print("已发送" if ok else "未发送（请检查 Webhook URL 配置）")
        return 0 if ok else 1
    if args.heartbeat:
        ok = maybe_send_heartbeat(cfg, state, log, None, force=True)
        print("已发送" if ok else "未发送（请检查 Webhook URL 配置）")
        return 0 if ok else 1
    if args.run_once:
        res = run_once(cfg, state, log, trigger="manual", dry_run=args.dry_run or cfg.bool("DRY_RUN", False), data_dir=DATA_DIR)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("status") in ("success", "dry_run") else 1
    if args.web:
        import juejin_claimer_web as web
        runner = Runner(cfg, log)
        runner.state = state
        stop_preview = threading.Event()

        def _preview_worker():
            while not stop_preview.is_set():
                runner.wake.wait(0.5)
                runner.wake.clear()
                pending = runner.pop_pending()
                if pending is not None:
                    try:
                        run_once(cfg, state, log, trigger=pending.get("trigger") or "manual",
                                 dry_run=bool(pending.get("dry_run")), data_dir=DATA_DIR)
                    finally:
                        runner.finish_run()

        threading.Thread(target=_preview_worker, daemon=True, name="juejin-preview-runner").start()
        host = args.web_host or "127.0.0.1"
        port = args.web_port or cfg.int("WEB_PORT", 39394)
        servers = web.start_servers(sys.modules[__name__], cfg, log, runner, host=host, port=port, bind_sockets=False, tcp=True)
        print(f"Web 预览已启动：{servers.urls[0] if servers.urls else ''}（按 Ctrl+C 退出）")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        stop_preview.set()
        servers.shutdown_all()
        return 0
    if args.daemon:
        stop_event = threading.Event()

        def _sig(_signum, _frame):
            stop_event.set()

        try:
            signal.signal(signal.SIGTERM, _sig)
            signal.signal(signal.SIGINT, _sig)
        except Exception:  # noqa: BLE001
            pass
        runner = Runner(cfg, log)
        daemon_loop(sys.modules[__name__], cfg, state, log, runner, stop_event)
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())