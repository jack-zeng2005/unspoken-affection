"""Render the Wuyan desktop promo (720x1280, silent) with PIL + ffmpeg.

Run:  .venv/Scripts/python.exe -B -u -X utf8 docs/promo/build/render_promo.py
Needs an ffmpeg binary (set PROMO_FFMPEG or have ffmpeg on PATH).
The demo screenshots live in docs/promo/assets/screens and WUYAN_HOME is isolated to docs/promo/.demo_home.
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT
PROMO = ROOT / "docs" / "promo"
ASSETS = PROMO / "assets"
SCREENS = ASSETS / "screens"
VOICE = ASSETS / "voice"
BUILD = PROMO / "build"

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

W, H, FPS = 720, 1280, 30
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_SERIF = r"C:\Windows\Fonts\georgia.ttf"

BG = (250, 250, 246)
GREEN = (47, 107, 85)
GREEN_DARK = (34, 80, 63)
INK = (32, 44, 40)
MUTED = (105, 116, 109)
MINT = (222, 236, 229)
BLUE = (228, 238, 241)
CREAM = (240, 230, 204)
PEACH = (246, 227, 219)
WHITE = (255, 255, 255)
LIME = (167, 235, 203)
DARK = (23, 65, 52)
DARK2 = (15, 46, 37)
SOFT_WHITE = (247, 250, 247)

_font_cache = {}
_serif_cache = {}


def F(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)
    return _font_cache[key]


def FS(size: int):
    """Brand-name serif face (Latin wordmark: unspoken affection)."""
    if size not in _serif_cache:
        _serif_cache[size] = ImageFont.truetype(FONT_SERIF, size)
    return _serif_cache[size]


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease_out(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_in_out(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def fade(t, start, duration=0.45):
    if t < start:
        return 0.0
    return ease_out((t - start) / duration)


def mix(a, b, k):
    return tuple(int(round(a[i] * (1 - k) + b[i] * k)) for i in range(3))


def vertical_gradient(top, bottom):
    img = Image.new("RGB", (1, H))
    px = img.load()
    for y in range(H):
        px[0, y] = mix(top, bottom, y / (H - 1))
    return img.resize((W, H))


def make_bg(top, bottom, blobs):
    base = vertical_gradient(top, bottom).convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for cx, cy, r, colour, alpha in blobs:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=colour + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(55))
    return Image.alpha_composite(base, layer).convert("RGB")


BGS = {}


def build_backgrounds():
    BGS["hook"] = make_bg((252, 248, 237), (231, 243, 235), [
        (645, -45, 290, MINT, 180), (-55, 950, 285, PEACH, 180),
        (655, 1180, 260, BLUE, 150), (100, 320, 150, CREAM, 90),
    ])
    BGS["auto"] = make_bg((239, 247, 242), (252, 249, 241), [
        (45, 70, 260, MINT, 170), (710, 880, 300, CREAM, 150),
        (625, 250, 190, BLUE, 120), (-60, 1190, 220, PEACH, 120),
    ])
    BGS["learn"] = make_bg((253, 249, 239), (232, 243, 235), [
        (-40, 120, 250, PEACH, 155), (730, 660, 270, BLUE, 125),
        (600, 1190, 300, MINT, 140), (80, 1020, 200, CREAM, 100),
    ])
    BGS["switch"] = make_bg((234, 245, 242), (252, 249, 240), [
        (-50, 330, 260, BLUE, 145), (750, 520, 280, MINT, 160),
        (360, 1210, 310, CREAM, 135),
    ])
    BGS["trust"] = make_bg((30, 81, 64), (14, 45, 36), [
        (90, 70, 310, (58, 127, 101), 155), (650, 1080, 320, (31, 91, 70), 175),
        (590, 230, 200, (41, 105, 82), 110),
    ])
    # Soft ring decoration on the dark scene
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for r in (260, 340, 420):
        od.ellipse((W - 190 - r, 260 - r, W - 190 + r, 260 + r),
                   outline=(218, 244, 231, 18), width=2)
    BGS["trust"] = Image.alpha_composite(BGS["trust"].convert("RGBA"), overlay).convert("RGB")
    BGS["closing"] = make_bg((252, 248, 238), (228, 241, 234), [
        (-30, 220, 270, MINT, 165), (730, 890, 290, PEACH, 165),
        (350, 1160, 300, BLUE, 130), (640, 90, 200, CREAM, 100),
    ])


# ---------------------------------------------------------------------------
# drawing helpers
# ---------------------------------------------------------------------------

def ctext(d, y, text, size, colour, bold=False, alpha=255, cx=W // 2):
    if alpha <= 0:
        return
    d.text((cx, y), text, font=F(size, bold), fill=colour + (int(alpha),), anchor="mm")


def ctext_en(d, y, text, size, colour, alpha=255, cx=W // 2):
    if alpha <= 0:
        return
    d.text((cx, y), text, font=FS(size), fill=colour + (int(alpha),), anchor="mm")


def ltext(d, x, y, text, size, colour, bold=False, alpha=255, anchor="lm"):
    if alpha <= 0:
        return
    d.text((x, y), text, font=F(size, bold), fill=colour + (int(alpha),), anchor=anchor)


def text_w(d, text, size, bold=False):
    return d.textlength(text, font=F(size, bold))


def fit_size(d, text, size, max_width, bold=False, minimum=16):
    while size > minimum and d.textlength(text, font=F(size, bold)) > max_width:
        size -= 1
    return size


def pill(d, text, cx, cy, size=22, bg=WHITE, fg=GREEN, bold=False, padx=16, pady=7,
         alpha=255, outline=None):
    tw = d.textlength(text, font=F(size, bold))
    w = int(tw + 2 * padx)
    h = size + 2 * pady
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=h // 2,
                        fill=bg + (int(alpha),),
                        outline=(outline + (int(alpha),)) if outline else None,
                        width=1 if outline else 0)
    d.text((cx, cy - 1), text, font=F(size, bold), fill=fg + (int(alpha),), anchor="mm")
    return w, h


def pill_row(d, items, cy, size=22, gap=10, alpha=255):
    """items: list of (text, bg, fg). Centres the whole row."""
    widths = [d.textlength(text, font=F(size, False)) + 32 for text, _, _ in items]
    total = sum(widths) + gap * (len(items) - 1)
    x = (W - total) / 2
    for i, (text, bg, fg) in enumerate(items):
        pill(d, text, x + widths[i] / 2, cy, size=size, bg=bg, fg=fg, alpha=alpha)
        x += widths[i] + gap


def pill_right(d, text, right, cy, size=20, bg=WHITE, fg=GREEN, alpha=255):
    w = d.textlength(text, font=F(size, False)) + 32
    pill(d, text, right - w / 2, cy, size=size, bg=bg, fg=fg, alpha=alpha)
    return w


def draw_topbar(d, section, dark=False):
    if dark:
        d.rounded_rectangle((48, 46, 90, 88), radius=14, fill=(222, 236, 229, 225))
        d.text((69, 66), "言", font=F(24, True), fill=(*GREEN, 255), anchor="mm")
        brand_w = FS(20).getlength("unspoken affection")
        d.text((102, 57), "unspoken affection", font=FS(20), fill=(234, 247, 240, 255), anchor="lm")
        d.text((102 + brand_w / 2, 81), "无言", font=F(19), fill=(190, 226, 210, 255), anchor="mm")
        pill_right(d, section, 672, 67, size=19, bg=(222, 236, 229), fg=GREEN, alpha=255)
    else:
        d.rounded_rectangle((48, 46, 90, 88), radius=14, fill=MINT + (255,))
        d.text((69, 66), "言", font=F(24, True), fill=GREEN + (255,), anchor="mm")
        brand_w = FS(20).getlength("unspoken affection")
        d.text((102, 57), "unspoken affection", font=FS(20), fill=GREEN + (255,), anchor="lm")
        d.text((102 + brand_w / 2, 81), "无言", font=F(19), fill=GREEN + (255,), anchor="mm")
        pill_right(d, section, 672, 67, size=19, bg=WHITE, fg=GREEN, alpha=230)


def draw_alpha_text(d, xy, text, size, colour, alpha, bold=False, anchor="mm"):
    if alpha <= 0:
        return
    d.text(xy, text, font=F(size, bold), fill=colour + (int(alpha),), anchor=anchor)


def screenshot_card(name: str, content_width: int, radius: int = 22, pad: int = 30):
    """Return an RGBA screenshot with rounded corners and soft shadow."""
    img = Image.open(SCREENS / name).convert("RGB")
    w = content_width
    h = int(round(img.height * w / img.width))
    img = img.resize((w, h), Image.Resampling.LANCZOS)
    cw, ch = w + pad * 2, h + pad * 2
    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    # shadow
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((pad, pad + 15, pad + w, pad + h + 15), radius=radius,
                         fill=(20, 48, 37, 95))
    shadow = shadow.filter(ImageFilter.GaussianBlur(20))
    out = Image.alpha_composite(out, shadow)
    # screenshot with rounded corners
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    layer = img.convert("RGBA")
    layer.putalpha(mask)
    out.alpha_composite(layer, (pad, pad))
    # hairline border
    ImageDraw.Draw(out).rounded_rectangle((pad - 1, pad - 1, pad + w, pad + h),
                                          radius=radius + 1, outline=(211, 225, 216, 255), width=2)
    return out


def paste_with_alpha(frame, layer, xy, alpha):
    if alpha <= 0:
        return
    x, y = int(xy[0]), int(xy[1])
    if alpha >= 254:
        frame.paste(layer, (x, y), layer)
    else:
        a = layer.getchannel("A").point(lambda v: int(v * alpha / 255))
        tmp = layer.copy()
        tmp.putalpha(a)
        frame.paste(tmp, (x, y), tmp)


# ---------------------------------------------------------------------------
# scenes
# ---------------------------------------------------------------------------

def render_hook(t: float):
    frame = BGS["hook"].copy()
    d = ImageDraw.Draw(frame, "RGBA")
    a = int(255 * fade(t, 0.05, 0.5))
    ctext_en(d, 102, "unspoken affection", 44, GREEN, alpha=a)
    ctext(d, 160, "无言", 30, MUTED, alpha=a)

    def bubble(text, cy, start, bg=WHITE, fg=INK, size=30, avatar="满", avatar_bg=PEACH):
        k = fade(t, start, 0.45)
        if k <= 0:
            return
        off = int((1 - k) * 24)
        tw = text_w(d, text, size)
        bw, bh = int(tw + 54), size + 40
        x = 130
        y = cy + off
        # subtle drop shadow
        d.rounded_rectangle((x + 2, y - bh // 2 + 5, x + bw + 2, y + bh // 2 + 5),
                            radius=bh // 2, fill=(35, 55, 45, int(22 * k)))
        d.rounded_rectangle((x, y - bh // 2, x + bw, y + bh // 2), radius=bh // 2,
                            fill=bg + (int(255 * k),), outline=(225, 232, 226, int(255 * k)))
        d.text((x + bw // 2, y - 1), text, font=F(size), fill=fg + (int(255 * k),), anchor="mm")
        d.ellipse((56, y - 28, 112, y + 28), fill=avatar_bg + (int(255 * k),))
        d.text((84, y - 1), avatar, font=F(22, True), fill=GREEN + (int(255 * k),), anchor="mm")

    bubble("今天被领导说了一顿，有点难受", 335, 0.42)
    bubble("算了，不说了，你忙吧", 432, 1.20)

    k = fade(t, 2.20, 0.55)
    if k > 0:
        ctext(d, int(590 + (1 - k) * 18), "怎么回？", 96, GREEN, bold=True, alpha=int(255 * k))
    a2 = int(255 * fade(t, 2.90, 0.5))
    ctext(d, 682, "不是不想关心，", 30, INK, alpha=a2)
    ctext(d, 724, "只是话到嘴边，常常只剩一句——", 30, INK, alpha=a2)

    chips = [("没事的", WHITE), ("别伤心", BLUE), ("他怎么这样啊", PEACH)]
    widths = [d.textlength(tx, font=F(26)) + 32 for tx, _ in chips]
    gap = 10
    x = (W - (sum(widths) + gap * (len(chips) - 1))) / 2
    for i, ((tx, bg), w) in enumerate(zip(chips, widths)):
        kc = fade(t, 3.25 + i * 0.08, 0.35)
        if kc > 0:
            pill(d, tx, x + w / 2, 792, size=26, bg=bg, fg=MUTED, alpha=int(255 * kc))
        x += w + gap
    a3 = int(255 * fade(t, 3.80, 0.5))
    ctext(d, 868, "其实，我想陪你一起吐槽，", 31, GREEN, bold=True, alpha=a3)
    ctext(d, 914, "也想好好安慰你。", 31, GREEN, bold=True, alpha=a3)
    kp = fade(t, 4.35, 0.45)
    if kp > 0:
        pill(d, "无言·把没说出口的在意，说出来。", W // 2, 1004, size=26, bg=MINT, fg=GREEN,
             bold=True, padx=22, pady=11, alpha=int(255 * kp))
    ctext(d, 1222, "情景演示 · 人物与对话均为虚构", 18, MUTED, alpha=210)
    return frame


# capture / session cards (built lazily after build_backgrounds)
CARDS = {}


def build_cards():
    CARDS["capture"] = screenshot_card("04_capture.png", 640)
    CARDS["session"] = screenshot_card("06_session_reply.png", 500)
    CARDS["position"] = screenshot_card("03_positioning.png", 620)


def render_auto(t: float):
    frame = BGS["auto"].copy()
    d = ImageDraw.Draw(frame, "RGBA")
    draw_topbar(d, "01 · 自动读屏")
    a = int(255 * fade(t, 0.05, 0.45))
    size1 = fit_size(d, "不用复制，不用切屏。", 50, 620, bold=True)
    ctext(d, 140, "不用复制，不用切屏。", size1, INK, bold=True, alpha=a)
    size2 = fit_size(d, "框一下，它自己看见。", 64, 630, bold=True)
    ctext(d, 222, "框一下，它自己看见。", size2, GREEN, bold=True, alpha=a)
    ctext(d, 288, "新消息自动读 · 本地离线 OCR", 24, MUTED, alpha=a)

    ka = fade(t, 0.42, 0.55)
    if ka > 0:
        yoff = int((1 - ka) * 36)
        card = CARDS["capture"]
        paste_with_alpha(frame, card, ((W - card.width) // 2, 302 + yoff), int(255 * ka))

    for i, (text, bg, fg, ts) in enumerate([
        ("本地离线 OCR", MINT, GREEN, 3.25),
        ("自动分辨我 / 对方", BLUE, GREEN, 3.55),
        ("截图不上传", PEACH, GREEN, 3.85),
    ]):
        kk = fade(t, ts, 0.4)
        if kk > 0:
            # draw a row of pills manually with fade: easiest build at fixed positions
            pass
    # row of pills with fade-in individually
    items = [("本地离线 OCR", MINT, GREEN, 3.25),
             ("自动分辨我 / 对方", BLUE, GREEN, 3.55),
             ("截图不上传", PEACH, GREEN, 3.85)]
    widths = [d.textlength(t, font=F(23)) + 32 for t, _, _, _ in items]
    gap = 10
    x = (W - (sum(widths) + gap * 2)) / 2
    for (text, bg, fg, ts), w in zip(items, widths):
        kk = fade(t, ts, 0.4)
        if kk > 0:
            pill(d, text, x + w / 2, 980, size=23, bg=bg, fg=fg, alpha=int(255 * kk))
        x += w + gap
    a3 = int(255 * fade(t, 4.2, 0.5))
    ctext(d, 1052, "新消息自动识别，你只管聊。", 37, GREEN, bold=True, alpha=a3)
    a4 = int(255 * fade(t, 4.75, 0.5))
    ctext(d, 1106, "只在画面变化时识别 · 截图只在内存，不保存", 22, MUTED, alpha=a4)
    ctext(d, 1222, "情景演示 · 人物与对话均为虚构", 18, MUTED, alpha=200)
    return frame


def render_learn(t: float):
    frame = BGS["learn"].copy()
    d = ImageDraw.Draw(frame, "RGBA")
    draw_topbar(d, "02 · 把关心说出口")
    a = int(255 * fade(t, 0.05, 0.45))
    ctext(d, 150, "学你的说话习惯", fit_size(d, "学你的说话习惯", 62, 620, True), INK, True, a)
    ctext(d, 232, "把关心说出口", fit_size(d, "把关心说出口", 68, 620, True), GREEN, True, a)
    ctext(d, 305, "不用变得不像你——先站在 TA 这边，再把话说清楚。", 23, MUTED, alpha=a)

    cards = [
        ("学你的说话习惯", "短句 · 常用「嗯」「确实」「行吧」", MINT, 0.28),
        ("看见你已经做得好的", "认真时，会主动多问一句", BLUE, 0.68),
        ("也替你改掉不够好的", "只回一两个字 / 急着讲道理", PEACH, 1.08),
    ]
    for i, (title, body, bg, ts) in enumerate(cards):
        k = fade(t, ts, 0.45)
        if k <= 0:
            continue
        top = 352 + i * 108
        off = int((1 - k) * 18)
        d.rounded_rectangle((44, top + off, 676, top + 96 + off), radius=24,
                            fill=bg + (int(255 * k),))
        d.text((76, top + 30 + off), title, font=F(29, True), fill=GREEN + (int(255 * k),), anchor="lm")
        d.text((76, top + 68 + off), body, font=F(24), fill=INK + (int(255 * k),), anchor="lm")

    a_line = int(255 * fade(t, 1.9, 0.45))
    ctext(d, 730, "还是那句「算了，不说了，你忙吧」，可以这样接：", 24, MUTED, alpha=a_line)
    replies = [
        ("他怎么这样啊？到底说了你什么，跟我说说。", 2.30, 790),
        ("这也太气人了。要不要我陪你骂两句？", 2.80, 860),
        ("被说了肯定不好受。先歇会儿，想说的时候我听着。", 3.30, 930),
    ]
    for text, ts, cy in replies:
        k = fade(t, ts, 0.42)
        if k <= 0:
            continue
        kk = int(255 * k)
        fsize = fit_size(d, text, 27, 620)
        tw = d.textlength(text, font=F(fsize))
        w = int(tw + 52)
        off = int((1 - k) * 16)
        d.rounded_rectangle(((W - w) / 2, cy - 29 + off, (W + w) / 2, cy + 29 + off), radius=26,
                            fill=(214, 240, 223, kk))
        d.text((W / 2, cy - 1 + off), text, font=F(fsize), fill=INK + (kk,), anchor="mm")
    kf = fade(t, 4.8, 0.5)
    if kf > 0:
        al = int(255 * kf)
        ctext(d, 1008, "先和 TA 站在一起，再问发生了什么。", 30, GREEN, bold=True, alpha=al)
        ctext(d, 1058, "不是一句「没事的」，是让 TA 知道你在听。", 23, MUTED, alpha=al)
    ctext(d, 1222, "情景演示 · 人物与对话均为虚构", 18, MUTED, alpha=200)
    return frame

def render_switch(t: float):
    frame = BGS["switch"].copy()
    d = ImageDraw.Draw(frame, "RGBA")
    draw_topbar(d, "03 · 随时切换")
    a = int(255 * fade(t, 0.05, 0.45))
    ctext(d, 152, "换个人聊，", 58, INK, bold=True, alpha=a)
    ctext(d, 231, "不用重新设置。", 64, GREEN, bold=True, alpha=a)
    sub = "聊天对象自动跟随 · 双向定位随时改 · 按人保存 · 一键重置"
    ctext(d, 302, sub, fit_size(d, sub, 22, 650), MUTED, alpha=a)

    if t < 2.72:
        k = fade(t, 0.35, 0.5)
        if k > 0:
            card = CARDS["session"]
            yoff = int((1 - k) * 28)
            paste_with_alpha(frame, card, ((W - card.width) // 2, 326 + yoff), int(255 * k))
        # a small floating callout chip over the top of the candidate window
        kc = fade(t, 1.35, 0.4)
        if kc > 0:
            pill(d, "TA 发来新消息 → 自动出候选", W // 2, 338, size=21,
                 bg=WHITE, fg=GREEN, alpha=int(245 * kc), bold=True)
    else:
        k = fade(t, 2.72, 0.5)
        if k > 0:
            card = CARDS["position"]
            yoff = int((1 - k) * 28)
            paste_with_alpha(frame, card, ((W - card.width) // 2, 318 + yoff), int(255 * k))
        kn = fade(t, 3.1, 0.45)
        if kn > 0:
            al = int(255 * kn)
            d.rounded_rectangle((52, 926, 668, 1112), radius=28,
                                fill=(255, 255, 255, int(238 * kn)),
                                outline=(214, 228, 217, al), width=1)
            ctext(d, 968, "双向定位 · 随时可改", 34, GREEN, bold=True, alpha=al)
            ctext(d, 1021, "按联系人分别记住 · 没设过就留空", 23, INK, alpha=al)
            ctext(d, 1063, "一键重置，旧定位不会套到下一个人身上", 23, MUTED, alpha=al)
    ctext(d, 1238, "情景演示 · 人物与对话均为虚构", 17, MUTED, alpha=200)
    return frame


def render_trust(t: float):
    frame = BGS["trust"].copy()
    d = ImageDraw.Draw(frame, "RGBA")
    draw_topbar(d, "说明 · 不会自动发送", dark=True)
    a = int(255 * fade(t, 0.05, 0.45))
    ctext(d, 162, "它只出主意。", 78, (255, 255, 255), bold=True, alpha=a)
    ctext(d, 263, "发不发，你决定。", 54, LIME, bold=True, alpha=a)

    items = [
        "你复制、你修改、你发送",
        "不会自动发送消息",
        "不读微信数据库，不注入微信",
        "截图只在内存，不上传",
    ]
    for i, txt in enumerate(items):
        k = fade(t, 0.7 + i * 0.42, 0.42)
        if k <= 0:
            continue
        off = int((1 - k) * 18)
        y = 384 + i * 104 + off
        d.rounded_rectangle((48, y, 672, y + 86), radius=24,
                            fill=(255, 255, 255, int(24 * k)),
                            outline=(218, 244, 231, int(48 * k)), width=1)
        d.text((92, y + 43), "✓", font=F(34, True), fill=LIME + (int(255 * k),), anchor="mm")
        d.text((136, y + 42), txt, font=F(30, True), fill=(240, 250, 243, int(255 * k)), anchor="lm")
    an = int(255 * fade(t, 2.75, 0.45))
    ctext(d, 826, "本地离线识别 · 只有文字会发给你配置的模型", 23, (183, 224, 205), alpha=an)

    ab = fade(t, 3.7, 0.55)
    if ab > 0:
        al = int(255 * ab)
        ctext(d, int(940 + (1 - ab) * 14), "复制之后，在微信里自己发。", 44, LIME, bold=True, alpha=al)
        ctext(d, int(1008 + (1 - ab) * 14), "程序不会自动发送，也不需要你的微信密码。", 24,
              (196, 228, 213), alpha=al)
    ctext(d, 1222, "情景演示 · 人物与对话均为虚构", 18, (138, 177, 158), alpha=200)
    return frame


def render_closing(t: float):
    frame = BGS["closing"].copy()
    d = ImageDraw.Draw(frame, "RGBA")
    a = fade(t, 0.10, 0.7)
    if a > 0:
        al = int(255 * a)
        off = int((1 - a) * 18)
        ctext_en(d, 344 + off, "unspoken", 76, GREEN, alpha=al)
        ctext_en(d, 432 + off, "affection", 76, GREEN, alpha=al)
        ctext(d, 508 + off, "无言", 34, MUTED, alpha=int(al * 0.95))
    a2 = int(255 * fade(t, 0.75, 0.5))
    ctext(d, 660, "按你的说话习惯，", 52, INK, bold=True, alpha=a2)
    ctext(d, 735, "把在意说出口。", 54, GREEN, bold=True, alpha=a2)
    a3 = int(255 * fade(t, 1.35, 0.5))
    ctext(d, 828, "自动读屏，本地识别，发不发由你。", 26, MUTED, alpha=a3)
    a4 = fade(t, 1.9, 0.5)
    if a4 > 0:
        pill_row(d, [("Windows 10 / 11", WHITE, GREEN), ("本地离线 OCR", MINT, GREEN),
                     ("自备 API Key", BLUE, GREEN)], 935, size=22, gap=10, alpha=int(255 * a4))
    a5 = int(255 * fade(t, 2.4, 0.5))
    ctext(d, 1003, "复制到微信，看过再发。", 24, GREEN, alpha=a5)
    ctext(d, 1218, "情景演示 · 人物与对话均为虚构", 18, MUTED, alpha=210)
    return frame


# ---------------------------------------------------------------------------
# timeline and output
# ---------------------------------------------------------------------------
VOICE_DUR = {"s1": 4.42, "s2": 8.26, "s3": 7.32, "s4": 7.06, "s5": 7.90, "s6": 4.13}
# (key, voice, lead-in, tail)
RAW_SEG = [
    ("hook", "s1", 0.45, 1.15),
    ("auto", "s2", 0.28, 0.28),
    ("learn", "s3", 0.28, 0.30),
    ("switch", "s4", 0.28, 0.30),
    ("trust", "s5", 0.28, 0.35),
    ("closing", "s6", 0.30, 1.00),
]

# A static, fully-composed opening frame doubles as the chat-video thumbnail.
# Chat clients (WeChat) use the first frame as the cover; starting on an almost
# empty fade-in frame made the sent video look blank in the chat list.
# Global pacing: the first cut felt rushed.  Stretch every scene (and every
# local reveal animation by the same factor) by 25%.
PACE = 1.25
INTRO = 1.0 * PACE
COVER = None
SEGMENTS = []
_t = INTRO
for key, voice, lead, tail in RAW_SEG:
    dur = (lead + VOICE_DUR[voice] + tail) * PACE
    SEGMENTS.append({"key": key, "voice": voice, "start": _t, "end": _t + dur,
                     "audio_start": _t + lead * PACE, "voice_dur": VOICE_DUR[voice] * PACE})
    _t += dur
TOTAL = _t

RENDERERS = {"hook": render_hook, "auto": render_auto, "learn": render_learn,
             "switch": render_switch, "trust": render_trust, "closing": render_closing}


def scene_at(t):
    for seg in SEGMENTS:
        if seg["start"] <= t < seg["end"]:
            return seg
    return SEGMENTS[-1]


def get_cover():
    global COVER
    if COVER is None:
        COVER = render_hook(5.6).copy()
    return COVER


def render_frame(t):
    if t < INTRO:
        return get_cover().copy()
    if t < INTRO + 0.3 * PACE:
        # Soft dissolve from the poster into the animated opening.
        return Image.blend(get_cover(), render_hook((t - INTRO) / PACE), (t - INTRO) / (0.3 * PACE))
    seg = scene_at(t)
    local = (t - seg["start"]) / PACE
    img = RENDERERS[seg["key"]](local)
    # gentle global fade-in / fade-out against warm cream
    if t < 0.3:
        img = Image.blend(Image.new("RGB", (W, H), BG), img, t / 0.3)
    if TOTAL - t < 0.45:
        img = Image.blend(Image.new("RGB", (W, H), BG), img, max(0.0, (TOTAL - t) / 0.45))
    return img


def get_ffmpeg():
    cand = os.environ.get("PROMO_FFMPEG")
    if cand and Path(cand).is_file():
        return cand
    # local downloaded imageio-ffmpeg (may be removed after build)
    for p in (APP / "tests" / "_scratch" / "tools" / "pydeps" / "imageio_ffmpeg" / "binaries").glob("ffmpeg*.exe"):
        return str(p)
    for name in ("ffmpeg.exe", "ffmpeg"):
        from shutil import which
        w = which(name)
        if w:
            return w
    raise RuntimeError("ffmpeg not found; set PROMO_FFMPEG")


def render_video(video_only: Path):
    ffmpeg = get_ffmpeg()
    fps = FPS
    n_frames = int(math.ceil(TOTAL * fps))
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
           "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video_only)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    started = time.time()
    for i in range(n_frames):
        t = i / fps
        img = render_frame(t)
        proc.stdin.write(img.tobytes())
        if i % 150 == 0:
            print(f"frame {i}/{n_frames} t={t:.1f}s elapsed={time.time()-started:.1f}s", flush=True)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed with rc={rc}")
    print("video only done", video_only, "frames", n_frames, flush=True)


def decode_voice(path: Path):
    ffmpeg = get_ffmpeg()
    cmd = [ffmpeg, "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "44100", "pipe:1"]
    return np.frombuffer(subprocess.check_output(cmd), dtype=np.int16).astype(np.float32) / 32768.0


def make_bgm(sr=44100):
    total = int(TOTAL * sr)
    out = np.zeros(total, dtype=np.float32)
    # one gentle chord per scene-ish period; Cadd9 / Am7 / Fmaj7 / G6
    chords = [
        [130.81, 196.00, 261.63, 329.63, 293.66],
        [110.00, 164.81, 261.63, 329.63, 392.00],
        [87.31, 130.81, 220.00, 261.63, 329.63],
        [98.00, 146.83, 196.00, 246.94, 329.63],
    ]
    period = 4.0
    n = int(math.ceil(TOTAL / period)) + 1
    for i in range(n):
        chord = chords[i % len(chords)]
        start = int(i * period * sr)
        length = int((period + 1.2) * sr)
        end = min(total, start + length)
        if end <= start:
            continue
        tt = np.arange(end - start, dtype=np.float32) / sr
        env = np.minimum(tt / 0.9, 1.0) * np.minimum((length / sr - tt) / 0.9, 1.0)
        env = np.clip(env, 0, 1) ** 1.2
        notes = np.zeros(end - start, dtype=np.float32)
        for j, f in enumerate(chord):
            # slight detune between stereo-ish layers is ignored; mono pad is enough under voice
            notes += (np.sin(2 * math.pi * f * tt + j * 0.4) * 0.5 +
                      np.sin(2 * math.pi * f * 2 * tt + j * 0.7) * 0.10) * (0.30 if j > 1 else 0.22)
        out[start:end] += notes * env
    # keep the pad soft; fade at both ends
    fi = int(1.2 * sr)
    out[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)
    out[-fi:] *= np.linspace(1, 0, fi, dtype=np.float32)
    return out


def make_audio(out_wav: Path):
    sr = 44100
    total_n = int(TOTAL * sr)
    voice_mix = np.zeros(total_n, dtype=np.float32)
    for seg in SEGMENTS:
        data = decode_voice(VOICE / (seg["voice"] + ".mp3"))
        start = int(seg["audio_start"] * sr)
        end = min(total_n, start + len(data))
        if end > start:
            voice_mix[start:end] += data[:end - start]
    peak = float(np.max(np.abs(voice_mix))) or 1.0
    # normalise the narration to a comfortable peak
    voice_mix *= 0.86 / peak
    bgm = make_bgm(sr)
    # scale pad very low relative to voice RMS
    vr = float(np.sqrt(np.mean(voice_mix[voice_mix != 0] ** 2))) if np.any(voice_mix) else 0.05
    br = float(np.sqrt(np.mean(bgm ** 2))) or 1.0
    bgm *= (vr * 0.11) / br
    mix = voice_mix + bgm
    # no clipping, a touch of fade at ends
    mix = np.tanh(mix * 1.4) / 1.4
    pcm = np.clip(mix * 32767, -32768, 32767).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).reshape(-1)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(stereo.tobytes())
    print("audio written", out_wav, "peak", float(np.max(np.abs(mix))), "dur", total_n / sr, flush=True)


def write_srt(path: Path):
    lines = []

    def ts(x):
        ms = int(round(x * 1000))
        h = ms // 3600000; ms %= 3600000
        m = ms // 60000; ms %= 60000
        s = ms // 1000; ms %= 1000
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    texts = {
        "s1": "算了，不说了，你忙吧。这时候，怎么回？",
        "s2": "无言，你的聊天助手。框住微信聊天窗口，新消息自动读进来。不用复制，不用切屏。",
        "s3": "它先了解你的说话习惯，再替你把情商提高一点。先接住情绪，再把话说得更好。",
        "s4": "聊天对象换了，它自动跟随。双向定位随时改，按人记住，也能一键重置。",
        "s5": "只生成候选，复制和发送都由你来。不自动发消息，不读微信数据库，截图不上传。",
        "s6": "无言。保留你的习惯，说出更好的那一句。",
    }
    for i, seg in enumerate(SEGMENTS, 1):
        a = seg["audio_start"]; b = a + seg["voice_dur"]
        lines += [str(i), f"{ts(a)} --> {ts(b)}", texts[seg["voice"]], ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    print("srt written", path)


def write_script(path: Path):
    rows = ["# 无言 · 宣传片脚本", "",
            f"成片：720x1280 · 30 fps · {TOTAL:.1f} 秒 · 中文字幕硬字幕 / 中文旁白", "",
            "| 时间 | 画面 | 旁白 |", "|---|---|---|"]
    visuals = {
        "hook": "对话气泡：「今天被领导说了一顿，有点难受」「算了，不说了，你忙吧」→「怎么回？」",
        "auto": "第 4 步识别预览：框选微信聊天窗口、本地离线 OCR、自动分辨我/对方",
        "learn": "画像卡片：学你的说话习惯、看见你做得好的、改掉不够好的 → 候选：别自己闷着，我在。",
        "switch": "候选小窗（双向定位 + 3 组高情商候选）→ 双向定位随时改、按人保存、一键重置",
        "trust": "深绿底线页：只给候选、不自动发送、不读微信数据库、截图不上传",
        "closing": "无言 / 保留你的习惯，说出更好的那一句。",
    }
    texts = {
        "s1": "算了，不说了，你忙吧。这时候，怎么回？",
        "s2": "无言，你的聊天助手。框住微信聊天窗口，新消息自动读进来。不用复制，不用切屏。",
        "s3": "它先了解你的说话习惯，再替你把情商提高一点。先接住情绪，再把话说得更好。",
        "s4": "聊天对象换了，它自动跟随。双向定位随时改，按人记住，也能一键重置。",
        "s5": "只生成候选，复制和发送都由你来。不自动发消息，不读微信数据库，截图不上传。",
        "s6": "无言。保留你的习惯，说出更好的那一句。",
    }
    for seg in SEGMENTS:
        rows.append(f"| {seg['start']:.1f}–{seg['end']:.1f}s | {visuals[seg['key']]} | {texts[seg['voice']]} |")
    rows += ["", "说明：视频中人物「小满」、聊天内容、画像和候选均为虚构演示；不使用真实聊天数据。",
             "旁白：Microsoft Edge TTS（zh-CN-XiaoxiaoNeural，合成语音）。背景音乐为程序合成的柔和 pad。"]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def mux_music(ffmpeg: str, video_only: Path, final: Path) -> None:
    """Mux the CC0 Gymnopedie excerpt (27.08s-83.78s) under the slower cut.

    That section has the natural swells that line up with the montage:
    the first big lift lands as the "switch chat" scene starts, and a
    second swell lands on the "you decide whether to send" beat.
    """
    video_duration = math.ceil(TOTAL * FPS) / FPS
    fade_start = video_duration - 4.0
    music_start = 27.075
    music = ASSETS / "music" / "gymnopedie_no1.ogg"
    if not music.is_file():
        raise FileNotFoundError(music)
    audio_filter = (
        f"[1:a]atrim=duration={video_duration:.3f},asetpts=PTS-STARTPTS,"
        f"loudnorm=I=-18:TP=-1.5:LRA=7,"
        f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_start:.3f}:d=4.0,"
        f"aresample=48000[a]"
    )
    subprocess.check_call([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_only), "-ss", f"{music_start:.2f}", "-i", str(music),
        "-filter_complex", audio_filter,
        "-map", "0:v:0", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-shortest", "-movflags", "+faststart",
        "-metadata", "title=unspoken affection · 无言",
        "-metadata", "comment=Music: Erik Satie - Gymnopedie No.1 (CC0, perf. Teknopazzo, Wikimedia Commons)",
        str(final),
    ])


def main():
    build_backgrounds()
    build_cards()
    print("TOTAL", round(TOTAL, 2), [ (s["key"],round(s["start"],2),round(s["end"],2)) for s in SEGMENTS], flush=True)
    build = BUILD
    video_only = build / "video_only.mp4"
    audio_wav = build / "audio_mix.wav"
    final = PROMO / "wuyan-promo.mp4"
    for s in SEGMENTS:
        print("voice", s["voice"], "audio at", round(s["audio_start"],2), "ends", round(s["audio_start"]+s["voice_dur"],2))
    render_video(video_only)
    ffmpeg = get_ffmpeg()
    mux_music(ffmpeg, video_only, final)
    print("FINAL", final, final.stat().st_size, flush=True)
    # The first frame itself is the designed cover; save the same image too.
    get_cover().save(PROMO / "cover-hook.png")
    render_frame(TOTAL - 1.2).save(PROMO / "cover-ending.png")
    print("all done")


if __name__ == "__main__":
    main()
