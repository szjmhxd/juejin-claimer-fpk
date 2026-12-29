#!/usr/bin/env python3
"""CDP 集成测试：用本机 Chrome headless + 本地 mock 掘金页面跑通 run_once 全流程（纯标准库）。

覆盖：
1. 未签到 -> 点击签到 -> 进入抽奖页 -> 只点带免费标记的项 -> 捕获 lottery/draw 响应 -> 点击收下奖励；
2. 同日第二次运行 -> 已签到 + 免费次数 0 + 仅剩付费项 -> 判定今日已抽，绝不点击付费项；
3. 遇到访问异常/安全验证 -> 立即中断并记录 login_lost 通知，不点击抽奖。
本测试不会访问真实掘金站点。
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APP_DIR = os.path.join(ROOT, "vendor", "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)


def _load_core():
    spec = importlib.util.spec_from_file_location("juejin_claimer_core_it", os.path.join(APP_DIR, "juejin-claimer.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def find_chrome():
    cands = [
        os.environ.get("CHROME_PATH") or "",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    ]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class MockState:
    def __init__(self):
        self.reset()

    def reset(self, mode="free"):
        self.mode = mode  # free | used | captcha
        self.signed = False
        self.drawn = False
        self.points = 1000
        self.sign_clicks = 0
        self.draw_clicks = 0
        self.paid_clicks = 0
        self.claim_clicks = 0


class MockJuejinHandler(BaseHTTPRequestHandler):
    state: MockState = None  # type: ignore

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        st = self.state
        path = self.path.split("?")[0]
        if path == "/" or path == "/user/center/signin":
            if st.mode == "captcha":
                html = "<html><body><div>访问异常，请完成安全验证后重试</div></body></html>"
            else:
                btn_cls = "signedin btn" if st.signed else "signin btn"
                btn_txt = "已签到" if st.signed else "立即签到"
                html = f"""<!doctype html><html><head><meta charset="utf-8"><title>签到</title></head>
<body><div style="padding:20px"><h1>掘金签到</h1>
<button class="{btn_cls}" style="width:220px;height:56px;font-size:18px">{btn_txt}</button>
<div id="msg"></div></div>
<script>
var btn=document.querySelector('button.signin, button.signedin');
if(btn && btn.classList.contains('signin')){{
  btn.addEventListener('click', function(){{
    fetch('/signin', {{method:'POST'}}).then(function(r){{return r.json();}}).then(function(j){{
      if(j.ok){{ btn.className='signedin btn'; btn.textContent='已签到'; }}
    }});
  }});
}}
</script></body></html>"""
            return self._send(200, html, "text/html; charset=utf-8")
        if path == "/user/center/lottery":
            if st.mode == "captcha":
                html = "<html><body><div>请完成安全验证（滑块验证）</div></body></html>"
                return self._send(200, html, "text/html; charset=utf-8")
            if st.mode == "used" or st.drawn:
                html = """<!doctype html><html><head><meta charset="utf-8"><title>幸运抽奖</title></head>
<body><div style="padding:20px"><h1>幸运抽奖</h1><div id="free">免费抽奖次数：0</div>
<div id="turntable-item-0" class="turntable-item lottery" style="width:220px;height:88px;border:1px solid #ccc;margin:10px 0">单抽 200 矿石</div>
<div id="turntable-item-1" class="turntable-item" style="width:220px;height:88px;border:1px solid #ccc">十连抽</div>
</div>
<script>
document.querySelectorAll('.turntable-item').forEach(function(el){{
  el.addEventListener('click', function(){{ fetch('/paid_click', {{method:'POST'}}); }});
}});
</script></body></html>"""
                return self._send(200, html, "text/html; charset=utf-8")
            html = """<!doctype html><html><head><meta charset="utf-8"><title>幸运抽奖</title></head>
<body><div style="padding:20px"><h1>幸运抽奖</h1><div id="free">免费抽奖次数：1</div>
<div id="turntable-item-0" class="turntable-item lottery" style="width:220px;height:88px;border:1px solid #ccc;margin:10px 0"><div class="text text-free" style="font-size:18px">免费抽奖</div></div>
<div id="turntable-item-1" class="turntable-item lottery" style="width:220px;height:88px;border:1px solid #ccc">单抽 200 矿石</div>
<button id="claim" style="display:none;position:fixed;left:20px;top:10px;width:180px;height:50px;font-size:18px">收下奖励</button>
<div id="modal"></div>
</div>
<script>
document.getElementById('turntable-item-0').addEventListener('click', function(){
  fetch('/growth_api/v1/lottery/draw?aid=2608', {method:'POST'}).then(function(r){return r.json();}).then(function(j){
    document.getElementById('modal').innerHTML = '<div class="modal"><div class="title">恭喜获得 '+j.data.lottery_name+'</div></div>';
    var c = document.getElementById('claim');
    c.style.display = 'block';
    c.addEventListener('click', function(){ fetch('/claim_reward', {method:'POST'}); c.style.display='none'; });
  });
});
document.getElementById('turntable-item-1').addEventListener('click', function(){
  fetch('/paid_click', {method:'POST'});
});
</script></body></html>"""
            return self._send(200, html, "text/html; charset=utf-8")
        if path == "/growth_api/v2/get_today_status":
            return self._send(200, json.dumps({"err_no": 0, "err_msg": "success", "data": {"check_in_done": st.signed}}))
        if path == "/growth_api/v1/get_cur_point":
            return self._send(200, json.dumps({"err_no": 0, "err_msg": "success", "data": st.points}))
        if path == "/growth_api/v1/lottery_config/get":
            free = 1 if (st.mode == "free" and not st.drawn) else 0
            return self._send(200, json.dumps({"err_no": 0, "err_msg": "success", "data": {"free_count": free}}))
        return self._send(404, json.dumps({"err_no": 404, "err_msg": "not found"}))

    def do_POST(self):  # noqa: N802
        st = self.state
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        path = self.path.split("?")[0]
        if path == "/signin":
            st.sign_clicks += 1
            st.signed = True
            return self._send(200, json.dumps({"ok": True}))
        if path == "/growth_api/v1/lottery/draw":
            st.draw_clicks += 1
            if st.drawn:
                return self._send(200, json.dumps({"err_no": 1, "err_msg": "今日免费抽奖次数已用完"}))
            st.drawn = True
            st.points += 99
            return self._send(200, json.dumps({"err_no": 0, "err_msg": "success", "data": {"lottery_name": "99 矿石", "lottery_id": 7}}))
        if path == "/paid_click":
            st.paid_clicks += 1
            return self._send(200, json.dumps({"ok": True}))
        if path == "/claim_reward":
            st.claim_clicks += 1
            return self._send(200, json.dumps({"ok": True}))
        return self._send(404, json.dumps({"ok": False}))


class CdpIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chrome = find_chrome()
        if not cls.chrome:
            raise unittest.SkipTest("未找到本机 Chrome / Edge，可设置 CHROME_PATH 后重试")
        cls.mock_state = MockState()
        handler = type("BoundHandler", (MockJuejinHandler,), {"state": cls.mock_state})
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.web_port = cls.httpd.server_address[1]
        cls.httpd_thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.httpd_thread.start()
        cls.debug_port = free_port()
        cls.profile = tempfile.mkdtemp(prefix="juejin-cdp-profile-")
        cls.chrome_proc = subprocess.Popen([
            cls.chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-background-networking", "--window-size=1000,800",
            f"--remote-debugging-port={cls.debug_port}", f"--user-data-dir={cls.profile}", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.lib = _load_core()
        cls.base = f"http://127.0.0.1:{cls.web_port}"
        cls._orig = {
            "SIGNIN_URL": cls.lib.SIGNIN_URL, "LOTTERY_URL": cls.lib.LOTTERY_URL, "HOME_URL": cls.lib.HOME_URL,
            "API_TODAY": cls.lib.API_TODAY, "API_POINT": cls.lib.API_POINT, "API_LOTTERY_CONFIG": cls.lib.API_LOTTERY_CONFIG,
            "JS_PROBE": cls.lib.JS_PROBE,
        }
        # 等待 Chrome 调试端口就绪
        import urllib.request
        ready = False
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.debug_port}/json/version", timeout=2).read()
                ready = True
                break
            except Exception:
                time.sleep(0.25)
        if not ready:
            cls.tearDownClass()
            raise unittest.SkipTest("Chrome 调试端口未就绪")
        # 将真实掘金 URL/API 替换为本地 mock
        cls.lib.SIGNIN_URL = cls.base + "/user/center/signin?from=main_page"
        cls.lib.LOTTERY_URL = cls.base + "/user/center/lottery?from=sign_in_success"
        cls.lib.HOME_URL = cls.base + "/"
        cls.lib.API_TODAY = cls.base + "/growth_api/v2/get_today_status?aid=2608&spider=0"
        cls.lib.API_POINT = cls.base + "/growth_api/v1/get_cur_point?aid=2608&spider=0"
        cls.lib.API_LOTTERY_CONFIG = cls.base + "/growth_api/v1/lottery_config/get?aid=2608&spider=0"
        cls.lib.JS_PROBE = (cls._orig["JS_PROBE"]
                            .replace(cls._orig["API_TODAY"], cls.lib.API_TODAY)
                            .replace(cls._orig["API_POINT"], cls.lib.API_POINT)
                            .replace(cls._orig["API_LOTTERY_CONFIG"], cls.lib.API_LOTTERY_CONFIG))
        cls.tmp = tempfile.mkdtemp(prefix="juejin-cdp-data-")

    @classmethod
    def tearDownClass(cls):
        for k, v in getattr(cls, "_orig", {}).items():
            if hasattr(cls, "lib"):
                setattr(cls.lib, k, v)
        proc = getattr(cls, "chrome_proc", None)
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if getattr(cls, "httpd", None) is not None:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        for d in (getattr(cls, "profile", ""), getattr(cls, "tmp", "")):
            if d:
                shutil.rmtree(d, ignore_errors=True)

    def _new_env(self, name):
        d = os.path.join(self.tmp, name)
        os.makedirs(d, exist_ok=True)
        cfg = self.lib.Config(os.path.join(d, "juejin-claimer.env"))
        cfg.load()
        cfg.save({"CDP_BASE": f"http://127.0.0.1:{self.debug_port}", "RUN_JITTER_MIN": "0", "WEBHOOK_URL": "", "NOTIFY_COOLDOWN_HOURS": "6"})
        self.lib.configure_cdp(cfg)
        state = self.lib.State(os.path.join(d, "state.json"))
        state.load()
        log = self.lib.Logger(self.lib.log_file_path(d))
        return d, cfg, state, log

    def tearDown(self):
        # 结束后把 CDP 状态复位到 mock 默认值（各测试自己 reset）
        pass

    def test_01_free_draw_flow_and_never_paid(self):
        self.mock_state.reset("free")
        d, cfg, state, log = self._new_env("run1")
        res = self.lib.run_once(cfg, state, log, trigger="manual", data_dir=d)
        self.assertEqual(res["status"], "success", res.get("message"))
        self.assertTrue(res["signed_now"])
        self.assertTrue(res["lottery_done"])
        self.assertEqual(res["prize"], "99 矿石")
        self.assertEqual(self.mock_state.sign_clicks, 1)
        self.assertEqual(self.mock_state.draw_clicks, 1)
        self.assertEqual(self.mock_state.paid_clicks, 0)
        self.assertEqual(self.mock_state.claim_clicks, 1)
        self.assertEqual(res["ore_before"], 1000)
        self.assertEqual(res["ore_after"], 1099)
        # 轨迹与截图落盘
        run = self.lib.read_journal_run(d, res["journal_id"])
        self.assertIsNotNone(run)
        self.assertTrue(len(run["steps"]) >= 5)
        self.assertTrue(any(s.get("shot") for s in run["steps"]))
        titles = [s["title"] for s in run["steps"]]
        self.assertIn("点击免费抽奖", titles)
        self.assertIn("抽奖成功", titles)
        # 日志没有异常
        log_text = "\n".join(log.read_tail(200)[0])
        self.assertIn("抽奖成功", log_text)
        # 运行成功后通知记录（未配置 Webhook -> 记录未发送但不报错）
        self.assertEqual(res["status"], "success")

    def test_02_second_run_same_day_already_no_paid_click(self):
        # 依赖 test_01 留下的 mock_state.signed=True, drawn=True；若单独运行则先做准备
        if not (self.mock_state.signed and self.mock_state.drawn):
            self.mock_state.reset("free")
            self.mock_state.signed = True
            self.mock_state.drawn = True
            self.mock_state.points = 1099
        draw_before = self.mock_state.draw_clicks
        paid_before = self.mock_state.paid_clicks
        d, cfg, state, log = self._new_env("run2")
        res = self.lib.run_once(cfg, state, log, trigger="manual", data_dir=d)
        self.assertEqual(res["status"], "success", res.get("message"))
        self.assertTrue(res["already_drawn"])
        self.assertFalse(res["lottery_done"])
        self.assertEqual(res["free_count"], 0)
        self.assertEqual(self.mock_state.sign_clicks, 1)  # 已签到，不重复点击
        self.assertEqual(self.mock_state.draw_clicks, draw_before)
        self.assertEqual(self.mock_state.paid_clicks, paid_before)

    def test_03_captcha_interrupts_without_click(self):
        self.mock_state.reset("captcha")
        d, cfg, state, log = self._new_env("run3")
        res = self.lib.run_once(cfg, state, log, trigger="manual", data_dir=d)
        self.assertEqual(res["status"], "login_lost")
        self.assertEqual(res["login_state"], "security_check")
        self.assertEqual(self.mock_state.sign_clicks, 0)
        self.assertEqual(self.mock_state.draw_clicks, 0)
        self.assertEqual(self.mock_state.paid_clicks, 0)
        notifs = state.data.get("notifications") or []
        self.assertTrue(notifs)
        self.assertEqual(notifs[0]["event"], "login_lost")
        run = self.lib.read_journal_run(d, res["journal_id"])
        self.assertEqual(run["status"], "login_lost")


if __name__ == "__main__":
    unittest.main(verbosity=2)