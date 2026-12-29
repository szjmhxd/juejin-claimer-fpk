#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成用于本地预览/截图检查的演示数据（仅测试用，不含真实账号信息）。"""
import json
import os
import sys
import time
from datetime import datetime

try:
    from PIL import Image, ImageDraw
except Exception:  # noqa: BLE001
    Image = None


def seed(data_dir):
    os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)
    os.makedirs(os.path.join(data_dir, "journal", "20261229-083512-demo"), exist_ok=True)
    env = os.path.join(data_dir, "juejin-claimer.env")
    with open(env, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("RUN_TIMES=08:30\nRUN_JITTER_MIN=20\nWEBHOOK_URL=https://hub.example.com/hook/whk_demo_secret\n")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today = datetime.now().strftime("%Y-%m-%d")
    run = {
        "id": "20261229-083512-demo", "time": today + " 08:35:12", "ts": time.time() - 1800, "trigger": "scheduled",
        "dry_run": False, "status": "success", "message": "今日签到完成；免费抽奖获得「99矿石」",
        "signed_today": True, "signed_now": True, "sign_gain": 5, "lottery_done": True, "already_drawn": False,
        "prize": "99矿石", "free_count": 1, "ore_before": 1000, "ore_after": 1104, "login_state": "logged_in",
        "login_detail": "已登录（今日未签到）", "journal_id": "20261229-083512-demo", "url": "https://juejin.cn/user/center/lottery?from=sign_in_success",
        "duration_s": 28.4,
    }
    history = [run, {
        "id": "20261228-083210-demo", "time": "2026-12-28 08:32:10", "trigger": "scheduled", "status": "success",
        "message": "签到完成；今日免费抽奖次数已用完", "signed_today": True, "signed_now": True, "lottery_done": False,
        "already_drawn": True, "prize": "", "free_count": 0, "ore_before": 980, "ore_after": 995,
    }, {
        "id": "20261227-083001-demo", "time": "2026-12-27 08:30:01", "trigger": "scheduled", "status": "failed",
        "message": "点击免费抽奖后未捕获到 lottery/draw 响应，也未出现中奖提示", "signed_today": True, "signed_now": True,
        "lottery_done": False, "already_drawn": False, "prize": "", "ore_before": 975, "ore_after": 980,
    }]
    state = {
        "version": 1, "history": history,
        "last_run": run,
        "notifications": [{"time": today + " 08:35:13", "ts": time.time() - 1799, "event": "run_success", "label": "签到抽奖成功", "level": "info", "message": "掘金每日任务完成：签到成功（+5 矿石）；免费抽奖获得「99矿石」，当前矿石 1104", "ok": True, "note": "已发送（统一渠道）", "channel": "统一", "test": False}],
        "notify": {}, "schedule": {"jitter": {"2026-12-30 08:30": 540}}, "retry": {},
        "login": {"state": "logged_in", "detail": "已登录（今日已签到）", "time": today + " 08:35:10", "ts": time.time() - 1802, "signed_today": True},
        "heartbeat": {"last_attempt": now, "last_attempt_ts": time.time() - 600, "last_sent_ts": time.time() - 600, "last_ok": now, "count": 3, "interval_min": 30},
    }
    with open(os.path.join(data_dir, "state.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
    log_path = os.path.join(data_dir, "logs", "claimer.log")
    with open(log_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join([
            f"[{today} 08:35:00] [INFO] 开始执行（触发：scheduled，run_id=20261229-083512-demo，dry_run=False）",
            f"[{today} 08:35:04] [INFO] 打开掘金签到页",
            f"[{today} 08:35:07] [INFO] 登录态：已登录（今日未签到），免费抽奖次数 0",
            f"[{today} 08:35:11] [INFO] 签到成功：今日签到已完成",
            f"[{today} 08:35:18] [INFO] 检查幸运抽奖页：免费次数=1；判定=draw（检测到免费抽奖按钮）",
            f"[{today} 08:35:20] [INFO] 点击免费抽奖 坐标 (612, 486) 文字「免费抽奖」",
            f"[{today} 08:35:26] [INFO] 抽奖成功：获得 99矿石",
            f"[{today} 08:35:34] [INFO] 本轮结束：成功 — 今日签到完成；免费抽奖获得「99矿石」",
            f"[{today} 08:35:35] [INFO] Webhook Hub 统一渠道通知成功（签到抽奖成功，HTTP 200）",
        ]) + "\n")
    run_dir = os.path.join(data_dir, "journal", "20261229-083512-demo")
    steps = [
        {"n": 1, "title": "打开掘金签到页", "time": "08:35:04", "ts": time.time() - 1820, "level": "info", "msg": "https://juejin.cn/user/center/signin?from=main_page", "click": None, "url": "https://juejin.cn/user/center/signin?from=main_page", "shot": "step-01.png"},
        {"n": 2, "title": "检查登录与签到状态", "time": "08:35:07", "ts": time.time() - 1817, "level": "info", "msg": "已登录（今日未签到）", "click": None, "url": "", "shot": "step-02.png"},
        {"n": 3, "title": "点击立即签到", "time": "08:35:11", "ts": time.time() - 1813, "level": "info", "msg": "坐标 (480, 520) 按钮「立即签到」", "click": {"x": 480, "y": 520, "text": "立即签到"}, "url": "", "shot": "step-03.png"},
        {"n": 4, "title": "打开幸运抽奖页", "time": "08:35:15", "ts": time.time() - 1809, "level": "info", "msg": "免费次数=1；判定=draw（检测到免费抽奖按钮）", "click": None, "url": "https://juejin.cn/user/center/lottery?from=sign_in_success", "shot": "step-04.png"},
        {"n": 5, "title": "点击免费抽奖", "time": "08:35:20", "ts": time.time() - 1804, "level": "info", "msg": "坐标 (612, 486) 文字「免费抽奖」", "click": {"x": 612, "y": 486, "text": "免费抽奖"}, "url": "", "shot": "step-05.png"},
        {"n": 6, "title": "抽奖成功", "time": "08:35:26", "ts": time.time() - 1798, "level": "info", "msg": "获得：99矿石", "click": None, "url": "", "shot": "step-06.png"},
    ]
    with open(os.path.join(run_dir, "journal.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"run_id": "20261229-083512-demo", "trigger": "scheduled", "started_at": today + " 08:35:00", "started_ts": time.time() - 1824, "finished_at": today + " 08:35:34", "finished_ts": time.time() - 1790, "status": "success", "summary": "今日签到完成；免费抽奖获得「99矿石」", "steps": steps}, fh, ensure_ascii=False, indent=2)
    if Image is not None:
        for i in range(1, 7):
            img = Image.new("RGB", (640, 400), "#f5f5f7")
            d = ImageDraw.Draw(img)
            d.rectangle([0, 0, 640, 44], fill="#ffffff")
            d.rectangle([24, 70, 616, 370], outline="#d1d1d6", width=2, fill="#ffffff")
            d.text((36, 54), f"Demo screenshot step {i}", fill="#1d1d1f")
            d.rectangle([220, 170, 420, 230], fill="#f4b942" if i != 5 else "#e07a17")
            d.text((292, 192), f"Step {i}", fill="#ffffff")
            img.save(os.path.join(run_dir, f"step-{i:02d}.png"))


if __name__ == "__main__":
    seed(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "data-demo"))
    print("demo data seeded")