#!/usr/bin/env python3
"""生成 juejin-claimer 应用图标（256px / 64px）。依赖 Pillow，仅开发时使用。"""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SIZE = 1024


def _gradient(size, c1, c2):
    img = Image.new("RGB", (size, size), c1)
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2.0 * (size - 1))
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    return img


def build_icon():
    c1 = (0xFF, 0x9A, 0x1A)
    c2 = (0xF2, 0x5F, 0x0B)
    grad = _gradient(SIZE, c1, c2)
    mask = Image.new("L", (SIZE, SIZE), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([40, 40, SIZE - 40, SIZE - 40], radius=230, fill=255)
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    canvas.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(canvas)
    # 金币外圈与内圈
    cx, cy = SIZE // 2, int(SIZE * 0.47)
    r_out, r_in = 236, 190
    d.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], fill=(255, 255, 255, 245))
    d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=(0xFF, 0x9A, 0x14, 255))
    # 金币高光弧线
    d.arc([cx - r_in, cy - r_in, cx + r_in, cy + r_in], start=205, end=320, fill=(255, 255, 255, 170), width=16)

    # 中央「掘」字
    font = None
    for cand in (
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "msyhbd.ttc"),
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "simhei.ttf"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    ):
        if os.path.exists(cand):
            font = ImageFont.truetype(cand, 232)
            break
    if font is not None:
        bbox = d.textbbox((0, 0), "掘", font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1] - 4), "掘", font=font, fill=(255, 255, 255, 255))
    else:
        # 无字体时退化为白色菱形星标
        star = [(cx, cy - 120), (cx + 38, cy - 38), (cx + 120, cy), (cx + 38, cy + 38),
                (cx, cy + 120), (cx - 38, cy + 38), (cx - 120, cy), (cx - 38, cy - 38)]
        d.polygon(star, fill=(255, 255, 255, 255))

    # 底部飘带（代表每日签到）
    d.rounded_rectangle([SIZE // 2 - 230, int(SIZE * 0.79), SIZE // 2 + 230, int(SIZE * 0.90)],
                        radius=56, fill=(255, 255, 255, 235))
    try:
        sfont = ImageFont.truetype(font.path, 86) if font is not None else ImageFont.load_default()
    except Exception:  # noqa: BLE001
        sfont = font or ImageFont.load_default()
    text = "每日免费抽奖"
    bbox = d.textbbox((0, 0), text, font=sfont)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    ty = int(SIZE * 0.845) - th / 2 - bbox[1]
    d.text((SIZE / 2 - tw / 2 - bbox[0], ty), text, font=sfont, fill=(0xC2, 0x41, 0x0C, 255))
    return canvas


def main():
    icon = build_icon()
    targets = [
        (os.path.join(ROOT, "fpk", "ui", "images", "icon_256.png"), 256),
        (os.path.join(ROOT, "fpk", "ui", "images", "icon_64.png"), 64),
        (os.path.join(ROOT, "fpk", "ICON_256.PNG"), 256),
        (os.path.join(ROOT, "fpk", "ICON.PNG"), 64),
    ]
    for path, px in targets:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        icon.resize((px, px), Image.LANCZOS).save(path, "PNG", optimize=True)
        print(f"wrote {os.path.relpath(path, ROOT)} ({px}x{px}, {os.path.getsize(path)} B)")


if __name__ == "__main__":
    sys.exit(main())