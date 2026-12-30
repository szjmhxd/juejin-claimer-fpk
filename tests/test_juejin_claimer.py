#!/usr/bin/env python3
"""juejin-claimer 单元测试（纯标准库 unittest）。

覆盖：免费抽奖安全判定（绝不点付费）、响应解析、登录态/验证码分类、调度与随机延迟、
配置与状态、日志切割、步骤轨迹、Webhook payload 与渠道选择、Cookie 域过滤、Web 接口。
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APP_DIR = os.path.join(ROOT, "vendor", "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)


def _load_core():
    path = os.path.join(APP_DIR, "juejin-claimer.py")
    spec = importlib.util.spec_from_file_location("juejin_claimer_core", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lib = _load_core()
web = importlib.import_module("juejin_claimer_web")

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lK3VAAAAAElFTkSuQmCC"
)


class FakeShotPage:
    def __init__(self):
        self.calls = 0

    def screenshot(self, path):
        self.calls += 1
        with open(path, "wb") as fh:
            fh.write(TINY_PNG)
        return path


def make_cfg(tmp, **values):
    env = lib.Config(os.path.join(tmp, "juejin-claimer.env"))
    env.load()
    if values:
        updates = {k: str(v) for k, v in values.items()}
        env.save(updates)
    return env


class DrawSafetyTests(unittest.TestCase):
    """抽奖安全：只点带免费标记且不含付费字样的可见项，找不到就失败，绝不盲点付费。"""

    def test_free_item_chosen_when_paid_exists(self):
        lottery = {
            "freeCount": 1,
            "items": [
                {"id": "turntable-item-0", "cls": "turntable-item lottery", "text": "免费抽奖", "hasFree": True, "paid": False, "visible": True, "x": 100, "y": 200},
                {"id": "turntable-item-1", "cls": "turntable-item lottery", "text": "单抽 200 矿石", "hasFree": False, "paid": True, "visible": True, "x": 300, "y": 200},
            ],
        }
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "draw")
        self.assertEqual(d["target"]["id"], "turntable-item-0")
        self.assertFalse(d["target"]["paid"])

    def test_item_with_free_and_paid_text_is_not_clicked(self):
        # 整个抽奖区容器同时含免费与付费文案：不能确定点击落点，必须放弃
        lottery = {"freeCount": 1, "items": [
            {"id": "turntable-item-0", "text": "免费抽奖 单抽 200 矿石", "hasFree": True, "paid": True, "visible": True},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertNotEqual(d["action"], "draw")

    def test_free_count_zero_already(self):
        lottery = {"freeCount": 0, "items": [
            {"id": "turntable-item-0", "text": "单抽 200 矿石", "hasFree": False, "paid": True, "visible": True},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "already")
        self.assertNotIn("target", d)

    def test_only_paid_items_already(self):
        lottery = {"items": [
            {"id": "turntable-paid", "text": "单抽 200 矿石", "hasFree": False, "paid": True, "visible": True},
            {"id": "turntable-ten", "text": "十连抽", "hasFree": False, "paid": True, "visible": True},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "already")
        self.assertIn("付费", d["reason"])

    def test_free_count_positive_but_no_marked_button_never_blind_clicks(self):
        # 以前容易误点的场景：页面还有免费次数，但只找到 #turntable-item-0 且没有免费标记
        lottery = {"freeCount": 1, "items": [
            {"id": "turntable-item-0", "cls": "turntable-item", "text": "单抽 200", "hasFree": False, "paid": True, "visible": True},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "none")
        self.assertNotIn("target", d)

    def test_free_count_positive_with_plain_unmarked_item_is_none(self):
        lottery = {"freeCount": 2, "items": [
            {"id": "turntable-item-0", "cls": "turntable-item lottery", "text": "抽一次", "hasFree": False, "paid": False, "visible": True},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "none")
        self.assertIn("未确认", d["reason"])

    def test_already_hint(self):
        d = lib.choose_draw_target({"alreadyDrawnHint": True, "items": []})
        self.assertEqual(d["action"], "already")

    def test_invisible_free_item_not_chosen(self):
        lottery = {"items": [
            {"id": "turntable-item-0", "text": "免费抽奖", "hasFree": True, "paid": False, "visible": False},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "none")

    def test_free_button_text_standalone_candidate(self):
        lottery = {"items": [
            {"id": "", "cls": "btn primary", "text": "免费抽奖", "hasFree": True, "paid": False, "visible": True, "x": 10, "y": 20},
            {"id": "turntable-item-1", "cls": "turntable-item", "text": "单抽 200 矿石", "hasFree": False, "paid": True, "visible": True},
        ]}
        d = lib.choose_draw_target(lottery)
        self.assertEqual(d["action"], "draw")
        self.assertEqual(d["target"]["text"], "免费抽奖")


class ResponseParsingTests(unittest.TestCase):
    def test_draw_success(self):
        raw = json.dumps({"err_no": 0, "err_msg": "success", "data": {"lottery_name": "99 矿石", "lottery_id": 3}})
        p = lib.parse_draw_response(raw)
        self.assertTrue(p["ok"])
        self.assertEqual(p["prize"], "99 矿石")

    def test_draw_success_prize_name_and_bases(self):
        p = lib.parse_draw_response(json.dumps({"err_no": 0, "data": {"prize_name": "掘金鼠标垫"}}))
        self.assertEqual(p["prize"], "掘金鼠标垫")
        p2 = lib.parse_draw_response(json.dumps({"err_no": 0, "data": {"LotteryBases": [{"lottery_name": "A"}, {"lottery_name": "B"}]}}))
        self.assertEqual(p2["prize"], "A、B")

    def test_draw_already_used(self):
        p = lib.parse_draw_response(json.dumps({"err_no": 1, "err_msg": "今日免费抽奖次数已用完"}))
        self.assertFalse(p["ok"])
        self.assertTrue(p["already"])
        self.assertFalse(p["login_lost"])

    def test_draw_login_lost(self):
        p = lib.parse_draw_response(json.dumps({"err_no": 401, "err_msg": "未登录，请先登录"}))
        self.assertFalse(p["ok"])
        self.assertTrue(p["login_lost"])

    def test_invalid_body(self):
        p = lib.parse_draw_response("<html>403</html>")
        self.assertFalse(p["ok"])
        self.assertIsNone(p["err_no"])

    def test_pick_capture_filters_endpoint(self):
        captured = [
            {"url": "https://api.juejin.cn/growth_api/v1/get_cur_point", "body": json.dumps({"err_no": 0, "data": 100})},
            {"url": "https://api.juejin.cn/growth_api/v1/lottery/draw", "body": json.dumps({"err_no": 0, "data": {"lottery_name": "5 矿石"}})},
        ]
        p = lib.pick_draw_capture(captured)
        self.assertTrue(p["ok"])
        self.assertEqual(p["prize"], "5 矿石")
        self.assertIsNone(lib.pick_draw_capture([{"url": "https://api.juejin.cn/other", "body": "{}"}]))

    def test_point_and_today_text(self):
        self.assertEqual(lib.parse_point_text(json.dumps({"err_no": 0, "data": 1024})), 1024)
        self.assertEqual(lib.parse_point_text(json.dumps({"err_no": 0, "data": {"point": 88}})), 88)
        self.assertIsNone(lib.parse_point_text("<html>"))
        self.assertTrue(lib.parse_today_text(json.dumps({"err_no": 0, "data": {"check_in_done": True}})))
        self.assertFalse(lib.parse_today_text(json.dumps({"err_no": 0, "data": {"check_in_done": False}})))
        self.assertIsNone(lib.parse_today_text("not-json"))


class ProbeClassificationTests(unittest.TestCase):
    def test_captcha_has_priority_even_with_signed_flag(self):
        info = lib.classify_probe({"captchaHint": True, "signedToday": True, "hasSigninBtn": True})
        self.assertEqual(info["state"], "security_check")

    def test_access_error_is_security_check(self):
        info = lib.classify_probe({"accessError": True, "hasAvatar": True})
        self.assertEqual(info["state"], "security_check")
        self.assertIn("访问异常", info["detail"])

    def test_logged_in_signed_and_unsigned(self):
        self.assertEqual(lib.classify_probe({"signedToday": True})["state"], "logged_in")
        self.assertIn("已签到", lib.classify_probe({"signedToday": True})["detail"])
        self.assertIn("未签到", lib.classify_probe({"signedToday": False})["detail"])

    def test_login_entry(self):
        info = lib.classify_probe({"hasLoginEntry": True, "hasAvatar": True})
        self.assertEqual(info["state"], "not_logged_in")

    def test_point_or_avatar_logged_in(self):
        self.assertEqual(lib.classify_probe({"point": 500})["state"], "logged_in")
        self.assertEqual(lib.classify_probe({"hasAvatar": True})["state"], "logged_in")

    def test_unknown_not_logged_in(self):
        self.assertEqual(lib.classify_probe({})["state"], "not_logged_in")


class ScheduleTests(unittest.TestCase):
    def test_normalize_run_times(self):
        times, bad = lib.normalize_run_times("20:45, 8:30，08:30,25:00,abc")
        self.assertEqual(times, ["08:30", "20:45"])
        self.assertEqual(bad, ["25:00", "abc"])

    def test_normalize_limits_to_12(self):
        raw = ",".join(f"{i:02d}:00" for i in range(15))
        times, bad = lib.normalize_run_times(raw)
        self.assertEqual(len(times), 12)
        self.assertTrue(bad)

    def test_jitter_stable_and_in_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, RUN_JITTER_MIN=10)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            a = lib._jitter_seconds(cfg, state, "2026-12-30 08:30")
            b = lib._jitter_seconds(cfg, state, "2026-12-30 08:30")
            self.assertEqual(a, b)
            self.assertGreaterEqual(a, 0)
            self.assertLessEqual(a, 600)

    def test_upcoming_runs_after_now(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, RUN_TIMES="08:30,20:00", RUN_JITTER_MIN=0)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            now = lib.datetime(2026, 12, 29, 12, 0, 0)
            runs = lib.upcoming_runs(cfg, state, now=now, count=3)
            self.assertEqual(len(runs), 3)
            self.assertEqual(runs[0]["base"], "2026-12-29 20:00")
            self.assertEqual(runs[1]["base"], "2026-12-30 08:30")
            self.assertEqual(runs[2]["base"], "2026-12-30 20:00")
            for r in runs:
                self.assertGreater(r["ts"], now.timestamp())

    def test_next_scheduled_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, RUN_TIMES="08:30", RUN_JITTER_MIN=0)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            nxt = lib.next_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 29, 23, 0, 0))
            self.assertEqual(nxt["base"], "2026-12-30 08:30")

    def test_due_scheduled_run_fires_after_base_time_and_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, RUN_TIMES="08:30", RUN_JITTER_MIN=0)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            before = lib.datetime(2026, 12, 30, 8, 29, 0)
            self.assertIsNone(lib.due_scheduled_run(cfg, state, now=before))
            due = lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 30, 14, 0, 0))
            self.assertIsNotNone(due)
            self.assertEqual(due["base"], "2026-12-30 08:30")
            state.data.setdefault("schedule", {})["last_triggered_key"] = due["key"]
            state.save()
            self.assertIsNone(lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 30, 14, 1, 0)))
            # 次日同一时刻会再次到期
            nxt = lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 31, 8, 31, 0))
            self.assertIsNotNone(nxt)
            self.assertEqual(nxt["base"], "2026-12-31 08:30")

    def test_due_scheduled_run_waits_for_jitter(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, RUN_TIMES="08:30", RUN_JITTER_MIN=20)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            state.data.setdefault("schedule", {}).setdefault("jitter", {})["2026-12-30 08:30"] = 600
            state.save()
            self.assertIsNone(lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 30, 8, 39, 59)))
            due = lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 30, 8, 40, 1))
            self.assertIsNotNone(due)
            self.assertEqual(due["base"], "2026-12-30 08:30")

    def test_due_scheduled_run_catches_latest_missed_slot_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, RUN_TIMES="08:30,12:00", RUN_JITTER_MIN=0)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            due = lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 30, 13, 0, 0))
            self.assertEqual(due["base"], "2026-12-30 12:00")
            state.data.setdefault("schedule", {})["last_triggered_key"] = due["key"]
            state.save()
            self.assertIsNone(lib.due_scheduled_run(cfg, state, now=lib.datetime(2026, 12, 30, 13, 1, 0)))


class ConfigStateTests(unittest.TestCase):
    def test_defaults_and_env_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = os.path.join(tmp, "juejin-claimer.env")
            cfg = lib.Config(env_path)
            cfg.load()
            self.assertEqual(cfg.get("RUN_TIMES"), "08:30")
            self.assertEqual(cfg.get("CDP_BASE"), "http://127.0.0.1:16002")
            cfg.save({"RUN_TIMES": "09:00,21:00", "MAX_RETRIES": "3", "NOTIFY_SUCCESS": "0"})
            reloaded = lib.Config(env_path)
            reloaded.load()
            self.assertEqual(reloaded.get("RUN_TIMES"), "09:00,21:00")
            self.assertEqual(reloaded.int("MAX_RETRIES"), 3)
            self.assertFalse(reloaded.bool("NOTIFY_SUCCESS"))

    def test_mask_secret_hides_hook_token(self):
        masked = lib.mask_secret("http://100.100.10.77:8787/hook/juejin-claimer/supersecrettoken")
        self.assertNotIn("supersecrettoken", masked)
        self.assertIn("***", masked)
        self.assertEqual(lib.mask_secret(""), "")

    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "state.json")
            st = lib.State(sp)
            st.load()
            st.data["last_run"] = {"status": "success", "prize": "99 矿石"}
            st.save()
            st2 = lib.State(sp)
            st2.load()
            self.assertEqual(st2.data["last_run"]["prize"], "99 矿石")


class JournalLogTests(unittest.TestCase):
    def test_journal_records_steps_and_screenshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = FakeShotPage()
            j = lib.Journal(tmp, "20261229-083000-abcd", trigger="manual")
            step = j.add("点击免费抽奖", msg="坐标 (1, 2)", page=page, click={"x": 1, "y": 2, "text": "免费抽奖"}, url="https://juejin.cn/x")
            j.finish("success", "获得 99 矿石")
            self.assertEqual(step["n"], 1)
            self.assertEqual(page.calls, 1)
            data = lib.read_journal_run(tmp, "20261229-083000-abcd")
            self.assertEqual(data["status"], "success")
            self.assertEqual(len(data["steps"]), 1)
            self.assertEqual(data["steps"][0]["shot"], "step-01.png")
            self.assertEqual(data["steps"][0]["click"]["text"], "免费抽奖")
            full = lib.journal_file_path(tmp, "20261229-083000-abcd", "step-01.png")
            self.assertTrue(full and os.path.isfile(full))
            self.assertIsNone(lib.journal_file_path(tmp, "20261229-083000-abcd", "../state.json"))
            self.assertIsNone(lib.journal_file_path(tmp, "../x", "journal.json"))

    def test_journal_lists_runs_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rid, status in (("20261228-083000-aaaa", "success"), ("20261229-083000-bbbb", "failed")):
                j = lib.Journal(tmp, rid)
                j.finish(status, status)
                time.sleep(0.02)
            runs = lib.list_journal_runs(tmp, limit=10)
            self.assertEqual(runs[0]["run_id"], "20261229-083000-bbbb")
            self.assertEqual(runs[1]["run_id"], "20261228-083000-aaaa")

    def test_prune_keeps_running_and_newest(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, JOURNAL_RETENTION_DAYS=0)
            root = lib.journal_root(tmp)
            ids = []
            for i in range(4):
                rid = f"2026122{i}-080000-run{i}"
                j = lib.Journal(tmp, rid)
                j.finish("success", "ok")
                ids.append(rid)
                time.sleep(0.02)
            running = lib.Journal(tmp, "20261229-090000-running")
            lib.prune_journals(cfg, tmp, keep_max=2)
            names = sorted(os.listdir(root))
            # 4 个已完成里留最新 2 个 + running 永远跳过
            self.assertIn("20261223-080000-run3", names)
            self.assertIn("20261222-080000-run2", names)
            self.assertIn("20261229-090000-running", names)
            self.assertNotIn("20261220-080000-run0", names)
            self.assertEqual(len(names), 3)

    def test_log_rotation_and_archive_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, LOG_KEEP_FILES=2)
            log_path = lib.log_file_path(tmp)
            log = lib.Logger(log_path)
            log("line one")
            log("line two")
            self.assertEqual(len(log.read_tail(10)[0]), 2)
            archives = []
            for msg in ("a", "b", "c"):
                log(f"rotate {msg}")
                arch = lib.rotate_log_file(log_path, cfg, reason="test")
                self.assertTrue(arch and os.path.isfile(arch))
                archives.append(arch)
                time.sleep(0.01)
            # 保留最近 2 个归档
            listed = lib.list_log_archives(tmp)
            self.assertEqual(len(listed), 2)
            self.assertNotIn(os.path.basename(archives[0]), [a["name"] for a in listed])
            text = lib.read_log_archive(os.path.basename(archives[-1]), tmp)
            self.assertIn("rotate c", text)

    def test_log_tail_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = lib.Logger(lib.log_file_path(tmp))
            for i in range(5):
                log(f"msg {i}")
            tail = log.read_tail(3)[0]
            self.assertEqual(len(tail), 3)
            self.assertTrue(tail[-1].endswith("msg 4"))


class NotificationTests(unittest.TestCase):
    def _cfg(self, tmp, **kw):
        return make_cfg(tmp, **kw)

    def test_payload_events_and_fields(self):
        p = lib.build_success_payload({"signed_today": True, "signed_now": True, "sign_gain": 10, "lottery_done": True, "prize": "99 矿石", "ore_after": 1100})
        self.assertEqual(p["event"], "run_success")
        self.assertEqual(p["source"], "juejin-claimer")
        self.assertTrue(p["lottery_done"])
        self.assertEqual(p["prize"], "99 矿石")
        self.assertEqual(p["ore"], 1100)
        self.assertIn("99 矿石", p["message"])
        f = lib.build_failure_payload({"message": "未找到免费抽奖按钮"})
        self.assertEqual(f["event"], "run_failed")
        self.assertEqual(f["reason"], "未找到免费抽奖按钮")
        lg = lib.build_login_lost_payload("security_check", "出现验证码")
        self.assertEqual(lg["event"], "login_lost")
        self.assertEqual(lg["login_state"], "security_check")
        un = lib.build_unreachable_payload("cdp", "Chrome 浏览器 CDP 网关", "connection refused")
        self.assertEqual(un["event"], "unreachable")
        self.assertEqual(un["kind"], "cdp")
        hb = lib.build_heartbeat_payload(self._cfg(tempfile.mkdtemp()), lib.State(os.path.join(tempfile.mkdtemp(), "s.json")))
        self.assertEqual(hb["event"], "heartbeat")
        self.assertTrue(hb["heartbeat"])

    def test_notify_targets_respect_switches_and_special_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp, WEBHOOK_URL="http://127.0.0.1:1/hook/u", WEBHOOK_SPECIAL_URL="http://127.0.0.1:1/hook/s",
                            NOTIFY_SUCCESS="0", NOTIFY_LOGIN_LOST="1", NOTIFY_SPECIAL_LOGIN_LOST="1")
            # 成功关闭 -> 只可能走特殊渠道，但成功不属于特殊事件 -> 空
            self.assertEqual(lib.notify_targets(cfg, "run_success"), [])
            # 登录丢失：统一 + 特殊
            self.assertEqual([c for c, _ in lib.notify_targets(cfg, "login_lost")], ["统一", "特殊"])
            # 心跳只走统一渠道
            self.assertEqual([c for c, _ in lib.notify_targets(cfg, "heartbeat")], ["统一"])
            cfg.save({"NOTIFY_SPECIAL_LOGIN_LOST": "0"})
            self.assertEqual([c for c, _ in lib.notify_targets(cfg, "login_lost")], ["统一"])

    def test_deliver_notification_records_and_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp, WEBHOOK_URL="http://127.0.0.1:1/hook/u", NOTIFY_COOLDOWN_HOURS=6)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            log = lib.Logger(lib.log_file_path(tmp))
            payload = lib.build_failure_payload({"message": "未找到免费按钮"}, now=lib.datetime(2026, 12, 29, 8, 30))
            with mock.patch.object(lib, "post_webhook", return_value=True) as post:
                ok1 = lib.deliver_notification(cfg, state, payload, log, cooldown_key="failed:x")
                ok2 = lib.deliver_notification(cfg, state, payload, log, cooldown_key="failed:x")
            self.assertTrue(ok1)
            self.assertFalse(ok2)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(len(state.data["notifications"]), 2)

    def test_post_webhook_to_local_server(self):
        received = []

        class Handler(__import__("http.server").server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                received.append(json.loads(self.rfile.read(n).decode("utf-8")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        srv = __import__("http.server").server.HTTPServer(("127.0.0.1", 0), Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                cfg = self._cfg(tmp, WEBHOOK_URL=f"http://127.0.0.1:{srv.server_address[1]}/hook/juejin-claimer/tok123", WEBHOOK_TIMEOUT=5)
                state = lib.State(os.path.join(tmp, "state.json"))
                state.load()
                log = lib.Logger(lib.log_file_path(tmp))
                ok = lib.deliver_notification(cfg, state, lib.build_test_payload(), log, force=True, cooldown=False)
                self.assertTrue(ok)
                self.assertEqual(len(received), 1)
                self.assertEqual(received[0]["event"], "test")
                self.assertTrue(received[0]["test"])
                # 日志里不允许出现完整 Webhook Token
                log_text = "\n".join(log.read_tail(50)[0])
                self.assertNotIn("tok123", log_text)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp, WEBHOOK_URL="http://127.0.0.1:1/hook/u", HEARTBEAT_INTERVAL_MIN=30)
            state = lib.State(os.path.join(tmp, "state.json"))
            state.load()
            log = lib.Logger(lib.log_file_path(tmp))
            with mock.patch.object(lib, "post_webhook", return_value=True):
                ok = lib.maybe_send_heartbeat(cfg, state, log, force=True)
                ok2 = lib.maybe_send_heartbeat(cfg, state, log)
            self.assertTrue(ok)
            self.assertFalse(ok2)
            self.assertEqual(state.data["heartbeat"]["count"], 1)


class LoginMaskTests(unittest.TestCase):
    def test_mask_login_view_hides_raw(self):
        raw = {"state": "logged_in", "detail": "ok", "cookies": ["sessionid=secret"], "token": "abc", "point": 100}
        masked = lib.mask_login_view(raw)
        self.assertEqual(masked["state"], "logged_in")
        self.assertNotIn("sessionid=secret", json.dumps(masked, ensure_ascii=False))
        self.assertNotIn("token", masked)

    def test_safe_run_id(self):
        self.assertTrue(lib.safe_run_id("20261229-083000-abcd"))
        self.assertFalse(lib.safe_run_id("../x"))
        self.assertFalse(lib.safe_run_id(""))
        self.assertFalse(lib.safe_run_id("a/b"))


class WebApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="juejin-claimer-test-")
        cls._old_data_dir = lib.DATA_DIR
        lib.DATA_DIR = cls.tmp
        cls.cfg = make_cfg(cls.tmp)
        cls.log = lib.Logger(lib.log_file_path(cls.tmp))
        cls.runner = lib.Runner(cls.cfg, cls.log)
        cls.runner.state = lib.State(os.path.join(cls.tmp, "state.json"))
        cls.runner.state.load()
        cls.servers = web.start_servers(lib, cls.cfg, cls.log, cls.runner, host="127.0.0.1", port=0, bind_sockets=False, tcp=True)
        cls.port = cls.servers.tcp.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        try:
            cls.servers.shutdown_all()
        finally:
            lib.DATA_DIR = cls._old_data_dir
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def _get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def _post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_01_index_injects_base_and_csp(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as r:
            html = r.read().decode("utf-8")
            csp = r.headers.get("Content-Security-Policy") or ""
        self.assertIn('<base href="/">', html)
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)

    def test_02_health_and_overview(self):
        code, body = self._get("/api/health")
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertEqual(data["app"], "juejin-claimer")
        self.assertEqual(data["version"], lib.APP_VERSION)
        code, body = self._get("/api/overview")
        self.assertEqual(code, 200)
        ov = json.loads(body)
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["schedule"]["run_times"], ["08:30"])

    def test_03_settings_save_validation_and_masking(self):
        # 非法时间 -> 400
        code, body = self._post("/api/settings", {"run_times": "25:99"})
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])
        # 合法保存
        code, body = self._post("/api/settings", {
            "run_times": "09:15, 20:45",
            "run_jitter_min": 5,
            "max_retries": 1,
            "webhook_url": "http://127.0.0.1:8787/hook/juejin-claimer/topsecret",
        })
        self.assertEqual(code, 200, body)
        self.assertTrue(json.loads(body)["ok"])
        code, body = self._get("/api/settings")
        settings = json.loads(body)
        self.assertEqual(settings["run_times"], "09:15,20:45")
        self.assertEqual(settings["run_jitter_min"], 5)
        self.assertTrue(settings["webhook_url_set"])
        self.assertNotIn("topsecret", body)
        self.assertIn("***", settings["webhook_url_masked"])
        code, body = self._get("/api/overview")
        self.assertNotIn("topsecret", body)
        self.assertTrue(json.loads(body)["webhook_configured"])
        # 清理 webhook
        code, body = self._post("/api/settings", {"clear_webhook_url": True})
        self.assertEqual(code, 200)
        settings = json.loads(self._get("/api/settings")[1])
        self.assertFalse(settings["webhook_url_set"])

    def test_04_logs_rotate_download_and_archive(self):
        self.log("api test line 1")
        self.log("api test line 2")
        code, body = self._get("/api/logs?lines=50")
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertTrue(any("api test line 2" in line for line in data["lines"]))
        code, body = self._post("/api/logs/rotate", {})
        self.assertEqual(code, 200, body)
        archives = json.loads(body).get("archives") or []
        self.assertGreaterEqual(len(archives), 1)
        # 切割后当前日志为空，再记录一条
        self.log("after rotate")
        code, body = self._get("/api/logs?lines=50")
        self.assertTrue(any("after rotate" in line for line in json.loads(body)["lines"]))

    def test_05_journal_api_and_path_traversal(self):
        j = lib.Journal(self.tmp, "20261229-100000-test")
        j.add("打开掘金签到页", msg="页面加载完成", page=FakeShotPage(), url="https://juejin.cn/user/center/signin")
        j.finish("success", "获得 99 矿石")
        code, body = self._get("/api/journal/runs?limit=5")
        self.assertEqual(code, 200)
        runs = json.loads(body).get("items", [])
        self.assertGreaterEqual(len(runs), 1)
        code, body = self._get("/api/journal/run?id=20261229-100000-test")
        self.assertEqual(code, 200)
        run = json.loads(body)["run"]
        self.assertEqual(len(run["steps"]), 1)
        with urllib.request.urlopen(self.base + "/api/journal/file?run=20261229-100000-test&name=step-01.png", timeout=5) as r:
            png = r.read()
        self.assertEqual(png, TINY_PNG)
        code, body = self._get("/api/journal/run?id=../state")
        self.assertIn(code, (400, 404))

    def test_06_session_import_rejects_bad_payload(self):
        code, body = self._post("/api/session/import", {"cookies": []})
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])
        code, body = self._post("/api/session/import", {"cookies": "bad"})
        self.assertEqual(code, 400)

    def test_07_action_run_now_and_test_webhook_without_cdp(self):
        # 无 CDP 时立即执行返回排队/触发成功，不会崩溃（runner 由测试手动不消费队列）
        code, body = self._post("/api/actions/run-now", {"trigger": "manual"})
        self.assertIn(code, (200, 202, 409), body)
        self.assertIn("ok", json.loads(body))


    def test_08_agent_key_lifecycle_and_api(self):
        import socket
        old_host = os.environ.get("AGENT_API_HOST")
        old_port = os.environ.get("AGENT_API_PORT")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
        s.close()
        os.environ["AGENT_API_HOST"] = "127.0.0.1"
        os.environ["AGENT_API_PORT"] = str(free_port)
        created_id = None
        try:
            code, body = self._get("/api/agent-keys")
            self.assertEqual(code, 200)
            self.assertIn("keys", json.loads(body))
            code, body = self._post("/api/agent-keys", {"name": "单测调试", "ttl_minutes": 5})
            self.assertEqual(code, 200, body)
            data = json.loads(body)
            token = data.get("key") or ""
            self.assertTrue(token.startswith("jjk_"))
            self.assertTrue(data["server"]["running"])
            created_id = data["record"]["id"]
            self.assertEqual(sorted(data["keys"][0]["scopes"]), ["read", "run"])
            with open(os.path.join(self.tmp, "agent_keys.json"), encoding="utf-8") as fh:
                raw = fh.read()
            self.assertNotIn(token, raw)
            self.assertIn("hash", raw)

            agent_base = f"http://127.0.0.1:{free_port}"
            with urllib.request.urlopen(agent_base + "/api/agent/health", timeout=5) as r:
                self.assertEqual(json.loads(r.read().decode("utf-8"))["app"], "juejin-claimer")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(agent_base + "/api/agent/status", timeout=5)
            self.assertEqual(cm.exception.code, 401)

            def agent_get(path, key=token):
                req = urllib.request.Request(agent_base + path, headers={"Authorization": "Bearer " + key})
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))

            def agent_post(path, payload, key=token, header="Authorization"):
                headers = {"Content-Type": "application/json"}
                headers[header] = ("Bearer " + key) if header == "Authorization" else key
                req = urllib.request.Request(agent_base + path, data=json.dumps(payload).encode("utf-8"), method="POST", headers=headers)
                try:
                    with urllib.request.urlopen(req, timeout=5) as r:
                        return r.status, json.loads(r.read().decode("utf-8"))
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read().decode("utf-8"))

            code, st = agent_get("/api/agent/status")
            self.assertEqual(code, 200)
            self.assertTrue(st["ok"])
            self.assertIn("last_run", st)
            code, ov = agent_get("/api/agent/overview")
            self.assertTrue(ov["ok"])
            code, logs = agent_get("/api/agent/logs?lines=5")
            self.assertTrue(logs["ok"])
            code, latest = agent_get("/api/agent/journal/latest")
            self.assertTrue(latest["ok"])
            code, notifs = agent_get("/api/agent/notifications")
            self.assertTrue(notifs["ok"])
            code, settings = agent_get("/api/agent/settings")
            self.assertTrue(settings["ok"])
            self.assertNotIn("topsecret", json.dumps(settings))
            code, payload = agent_post("/api/agent/actions/run-now", {"dry_run": True}, header="X-API-Key")
            self.assertIn(code, (202, 409), payload)

            # 吊销后 Key 立即失效；最后一个有效 Key 被吊销后监听停止（连接被拒或 401 均可）
            code, body = self._post("/api/agent-keys/revoke", {"id": created_id})
            self.assertEqual(code, 200, body)
            rev = json.loads(body)
            self.assertFalse(rev["server"]["running"])
            created_id = None
            try:
                agent_get("/api/agent/status")
                self.fail("吊销最后一个 Key 后 Agent API 不应继续可用")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 401)
            except urllib.error.URLError:
                pass
        finally:
            if created_id:
                try:
                    self._post("/api/agent-keys/revoke", {"id": created_id})
                except Exception:  # noqa: BLE001
                    pass
            for k, v in (("AGENT_API_HOST", old_host), ("AGENT_API_PORT", old_port)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_09_ui_has_notify_tab_and_standalone(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as r:
            html = r.read().decode("utf-8")
        self.assertGreaterEqual(html.count('data-tab="notify"'), 2)
        with urllib.request.urlopen(self.base + "/app.js", timeout=5) as r:
            js = r.read().decode("utf-8")
        self.assertIn("openStandalone", js)
        self.assertIn("renderNotify", js)
        self.assertIn("agentPanelHtml", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)