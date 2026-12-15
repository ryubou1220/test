"""nobu と クリームくんの 西国三十三所 巡礼の旅 — 動画ジェネレーター

使い方:  python3 make_video.py [--preview]
出力:    output/saigoku_nobu_cream.mp4
"""
import math
import os
import random
import subprocess
import sys
import wave
from functools import lru_cache
from multiprocessing import Pool

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from temples import BIWA, TEMPLES

HERE = os.path.dirname(os.path.abspath(__file__))
A = os.path.join(HERE, "assets")
OUT = os.path.join(HERE, "output")
W, H, FPS = 1920, 1080, 30
PREVIEW = "--preview" in sys.argv

F_MARU = os.path.join(A, "fonts", "ZenMaruGothic-Bold.ttf")
F_MARU_B = os.path.join(A, "fonts", "ZenMaruGothic-Black.ttf")
F_MIN = os.path.join(A, "fonts", "ShipporiMincho-ExtraBold.ttf")


@lru_cache(maxsize=None)
def font(path, size):
    return ImageFont.truetype(path, size)


# ---------------------------------------------------------------- utilities
def ease_out(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_back(x):
    x = min(max(x, 0.0), 1.0)
    c = 1.7
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def clamp01(x):
    return min(max(x, 0.0), 1.0)


def kansuji(n):
    d = "〇一二三四五六七八九"
    if n < 10:
        return d[n]
    t, o = divmod(n, 10)
    return ("" if t == 1 else d[t]) + "十" + ("" if o == 0 else d[o])


def lerp_c(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def vgrad(w, h, top, bot):
    t = np.linspace(0, 1, h)[:, None, None]
    arr = np.array(top)[None, None, :] * (1 - t) + np.array(bot)[None, None, :] * t
    arr = np.repeat(arr, w, axis=1).astype(np.uint8)
    return Image.fromarray(arr, "RGB").convert("RGBA")


def text_c(d, xy, s, f, fill, anchor="mm", stroke=0, stroke_fill=None):
    d.text(xy, s, font=f, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=stroke_fill)


def with_alpha(im, a):
    if a >= 1:
        return im
    im = im.copy()
    al = im.getchannel("A").point(lambda v: int(v * a))
    im.putalpha(al)
    return im


def paste(base, im, x, y, alpha=1.0):
    if alpha <= 0:
        return
    base.alpha_composite(with_alpha(im, alpha), (int(x), int(y)))


# ---------------------------------------------------------------- characters
@lru_cache(maxsize=None)
def nobu_img(h=380):
    im = Image.open(os.path.join(A, "cut_nobu_raw.png")).convert("RGBA")
    # 腰から下（ネコ・ケーキ・クリームくん）を取り除き、裾をふんわり消す
    im = im.crop((0, 0, im.width, 470))
    a = np.array(im.getchannel("A")).astype(np.float32)
    hh, ww = a.shape
    a[350:, 200:] = 0  # 右下のクリームくん
    a[400:, :45] = 0  # 左下のネコ
    fade = np.clip((hh - np.arange(hh)) / 70.0, 0, 1)[:, None]
    a *= fade
    im.putalpha(Image.fromarray(a.astype(np.uint8)))
    im = im.crop(im.getbbox())
    return im.resize((int(im.width * h / im.height), h), Image.LANCZOS)


@lru_cache(maxsize=None)
def cream_img(h=300):
    im = Image.open(os.path.join(A, "cut_cream_raw.png")).convert("RGBA")
    a = np.array(im.getchannel("A"))
    a[a < 40] = 0
    im.putalpha(Image.fromarray(a))
    im = im.crop(im.getbbox())
    return im.resize((int(im.width * h / im.height), h), Image.LANCZOS)


def shadow(w):
    s = Image.new("RGBA", (w, w // 4), (0, 0, 0, 0))
    ImageDraw.Draw(s).ellipse((0, 0, w - 1, w // 4 - 1), fill=(0, 0, 0, 70))
    return s.filter(ImageFilter.GaussianBlur(6))


def draw_duo(base, cx, ground, t, walk_in=1.0, scale=1.0, hop=0.0):
    """nobu と クリームくんを並べて描く。t は秒。walk_in<1 の間は歩いて入ってくる"""
    n = nobu_img(int(380 * scale))
    c = cream_img(int(300 * scale))
    walking = walk_in < 1
    off = (1 - ease_out(walk_in)) * 700
    bob_n = abs(math.sin(t * 9)) * 16 * scale if walking else math.sin(t * 2.2) * 3 * scale
    bob_c = abs(math.sin(t * 9 + 1.2)) * 14 * scale if walking else math.sin(t * 2.6 + 1) * 3 * scale
    hop_y = -abs(math.sin(hop * math.pi)) * 60 * scale if hop > 0 else 0
    gap = int(40 * scale)
    nx = cx - n.width - gap // 2 + off
    cx2 = cx + gap // 2 + off
    for im, x, b in ((n, nx, bob_n), (c, cx2, bob_c)):
        sh = shadow(int(im.width * 0.9))
        paste(base, sh, x + im.width * 0.05, ground - sh.height // 2)
    paste(base, n, nx, ground - n.height - bob_n + hop_y)
    paste(base, c, cx2, ground - c.height - bob_c + hop_y)
    return nx, cx2, n, c


def bubble(base, x, y, s, f, alpha=1.0, tail="down"):
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t_, r, b = d0.textbbox((0, 0), s, font=f)
    pw, ph = r - l + 60, b - t_ + 36
    im = Image.new("RGBA", (pw + 4, ph + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, pw, ph), radius=ph // 2, fill=(255, 255, 255, 245), outline=(120, 80, 40, 255), width=4)
    tx = pw // 2
    d.polygon([(tx - 18, ph - 2), (tx + 18, ph - 2), (tx - 6, ph + 26)], fill=(255, 255, 255, 245))
    d.line([(tx - 18, ph), (tx - 6, ph + 26), (tx + 18, ph)], fill=(120, 80, 40, 255), width=4)
    d.text((pw // 2 + 2, ph // 2 + 2), s, font=f, fill=(80, 50, 30, 255), anchor="mm")
    a = ease_back(alpha)
    if a <= 0.01:
        return
    sc = max(a, 0.05)
    im2 = im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.LANCZOS)
    paste(base, im2, x - im2.width // 2, y - im2.height, min(1, alpha * 1.5))


# ---------------------------------------------------------------- scenery
SEASONS = {
    "spring": dict(sky=((150, 200, 245), (255, 225, 235)), mt=((120, 160, 130), (175, 200, 180)),
                   ground=(215, 200, 170), particle=(255, 180, 200), name="春"),
    "summer": dict(sky=((60, 150, 235), (190, 230, 255)), mt=((40, 120, 70), (110, 170, 120)),
                   ground=(210, 195, 160), particle=(255, 255, 255), name="夏"),
    "autumn": dict(sky=((90, 160, 230), (255, 215, 160)), mt=((170, 70, 40), (220, 150, 80)),
                   ground=(205, 180, 140), particle=(230, 80, 30), name="秋"),
    "winter": dict(sky=((140, 165, 200), (225, 232, 245)), mt=((120, 135, 160), (200, 210, 225)),
                   ground=(235, 238, 245), particle=(255, 255, 255), name="冬"),
}


def season_of(i):
    return ["spring", "summer", "autumn", "winter"][min(3, i * 4 // 33)]


def ridge(rng, w, base, amp, n=5):
    xs = np.arange(0, w + 1, 8)
    y = np.full(xs.shape, float(base))
    for k in range(n):
        f = rng.uniform(0.5, 3.5) * (k + 1) / w * 2 * math.pi
        y += amp / (k + 1) * np.sin(xs * f + rng.uniform(0, 6.28))
    return list(zip(xs.tolist(), y.tolist()))


def curve_roof(d, cx, y_eave, y_top, half_w, top_half, color, lift=18):
    pts = []
    for k in range(21):
        u = k / 20
        x = cx - half_w + (half_w - top_half) * u
        y = y_eave - (y_eave - y_top) * (u ** 1.8) - lift * (1 - u) ** 6
        pts.append((x, y))
    right = [(2 * cx - x, y) for x, y in reversed(pts)]
    poly = pts + right + [(cx + half_w - 10, y_eave + 14), (cx - half_w + 10, y_eave + 14)]
    d.polygon(poly, fill=color)
    d.line([(cx - top_half - 6, y_top), (cx + top_half + 6, y_top)], fill=(40, 40, 50), width=8)


def draw_hall(d, cx, gy, s, season):
    red, wall, roof = (196, 60, 40), (245, 235, 215), (70, 72, 85)
    if season == "winter":
        roof = (90, 95, 110)
    # 基壇と石段
    d.rectangle((cx - 330 * s, gy - 40 * s, cx + 330 * s, gy), fill=(170, 165, 155))
    for k in range(5):
        d.rectangle((cx - (90 - k * 6) * s, gy - (k + 1) * 8 * s, cx + (90 - k * 6) * s, gy - k * 8 * s),
                    fill=(190 - k * 6, 185 - k * 6, 175 - k * 6))
    # 本体
    bx0, bx1, by0, by1 = cx - 260 * s, cx + 260 * s, gy - 210 * s, gy - 40 * s
    d.rectangle((bx0, by0, bx1, by1), fill=wall)
    for k in range(7):
        x = bx0 + k * (bx1 - bx0) / 6
        d.rectangle((x - 9 * s, by0, x + 9 * s, by1), fill=red)
    d.rectangle((bx0, by0, bx1, by0 + 22 * s), fill=red)
    d.rectangle((cx - 60 * s, by0 + 50 * s, cx + 60 * s, by1), fill=(60, 35, 25))
    # 屋根（二重）
    curve_roof(d, cx, by0 + 6 * s, gy - 330 * s, 360 * s, 120 * s, roof, lift=26 * s)
    if season == "winter":
        curve_roof(d, cx, gy - 318 * s, gy - 338 * s, 180 * s, 118 * s, (250, 250, 255), lift=0)
    d.rectangle((cx - 150 * s, gy - 340 * s, cx + 150 * s, gy - 300 * s), fill=red)
    curve_roof(d, cx, gy - 330 * s, gy - 420 * s, 210 * s, 50 * s, roof, lift=18 * s)
    if season == "winter":
        curve_roof(d, cx, gy - 412 * s, gy - 428 * s, 110 * s, 48 * s, (250, 250, 255), lift=0)


def draw_pagoda(d, cx, gy, s, season):
    red, roof = (196, 60, 40), (70, 72, 85)
    d.rectangle((cx - 120 * s, gy - 30 * s, cx + 120 * s, gy), fill=(170, 165, 155))
    y = gy - 30 * s
    widths = [100, 85, 70]
    for k, wdt in enumerate(widths):
        d.rectangle((cx - wdt * s, y - 95 * s, cx + wdt * s, y), fill=red)
        d.rectangle((cx - 25 * s, y - 70 * s, cx + 25 * s, y), fill=(60, 35, 25))
        curve_roof(d, cx, y - 85 * s, y - 120 * s, (wdt + 75) * s, (wdt - 20) * s, roof, lift=22 * s)
        if season == "winter":
            curve_roof(d, cx, y - 113 * s, y - 126 * s, (wdt + 20) * s, (wdt - 22) * s, (250, 250, 255), lift=0)
        y -= 120 * s
    d.rectangle((cx - 5 * s, y - 130 * s, cx + 5 * s, y), fill=(150, 130, 70))
    for k in range(6):
        d.ellipse((cx - 14 * s, y - 25 * s - k * 18 * s, cx + 14 * s, y - 17 * s - k * 18 * s), fill=(160, 140, 80))


@lru_cache(maxsize=None)
def temple_bg(i):
    num, name, yomi, loc, honzon, msg, lat, lon, kind = TEMPLES[i]
    se = season_of(i)
    S = SEASONS[se]
    rng = np.random.default_rng(num * 7 + 3)
    im = vgrad(W, H, *S["sky"])
    d = ImageDraw.Draw(im)
    # 雲
    cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cl)
    for _ in range(6):
        x, y = rng.uniform(0, W), rng.uniform(40, 330)
        for k in range(5):
            r = rng.uniform(40, 90)
            cd.ellipse((x + k * 50 - r, y - r * 0.6, x + k * 50 + r, y + r * 0.6), fill=(255, 255, 255, 150))
    im.alpha_composite(cl.filter(ImageFilter.GaussianBlur(10)))
    d = ImageDraw.Draw(im)
    gy = 900
    # 山並み 3 層
    for k in range(3):
        col = lerp_c(S["mt"][1], S["mt"][0], k / 2)
        col = lerp_c(col, S["sky"][1], 0.45 * (2 - k) / 2)
        pts = ridge(rng, W, 430 + k * 110, 60 - k * 12)
        d.polygon(pts + [(W, H), (0, H)], fill=col)
        if se == "winter" and k == 0:
            d.line(pts, fill=(250, 250, 255), width=10)
    if kind == "sea":  # 天橋立
        d.rectangle((0, 620, W, gy), fill=(80, 150, 200))
        d.polygon([(120, 760), (1400, 650), (1420, 662), (140, 776)], fill=(70, 130, 60))
        for k in range(60):
            x = 140 + k * 21
            d.ellipse((x - 10, 745 - k * 1.8 - 14, x + 10, 745 - k * 1.8 + 4), fill=(40, 100, 50))
    if kind == "lake":  # 琵琶湖と竹生島
        d.rectangle((0, 600, W, gy), fill=(90, 160, 205))
        for k in range(12):
            y = 620 + k * 22
            d.line([(rng.uniform(0, W), y), (rng.uniform(0, W), y)], fill=(170, 210, 235), width=3)
        d.ellipse((300, 520, 1500, 760), fill=(60, 110, 70))
    if kind == "falls":  # 那智の滝
        d.polygon([(1640, 160), (1840, 160), (1880, 900), (1600, 900)], fill=(70, 90, 80))
        for k in range(14):
            x = 1705 + k * 6
            d.line([(x, 180), (x + rng.uniform(-6, 6), 880)], fill=(235, 245, 255), width=5)
    # 地面
    d.rectangle((0, gy, W, H), fill=S["ground"])
    d.rectangle((0, gy, W, gy + 6), fill=lerp_c(S["ground"], (0, 0, 0), 0.15))
    # 木々
    tcol = {"spring": (255, 190, 210), "summer": (50, 130, 70), "autumn": (225, 90, 40), "winter": (240, 244, 250)}[se]
    tl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(tl)
    for x in list(rng.uniform(820, 980, 2)) + list(rng.uniform(1780, 1900, 2)):
        td.rectangle((x - 8, gy - 170, x + 8, gy), fill=(100, 70, 50, 255))
        for _ in range(9):
            ox, oy, r = rng.uniform(-70, 70), rng.uniform(-260, -160), rng.uniform(45, 75)
            c2 = lerp_c(tcol, (0, 0, 0), rng.uniform(0, 0.15))
            td.ellipse((x + ox - r, gy + oy - r, x + ox + r, gy + oy + r), fill=c2 + (255,))
    # 寺
    if kind == "pagoda":
        draw_pagoda(td, 1350, gy, 1.25, se)
    else:
        draw_hall(td, 1350, gy, 1.0, se)
    im.alpha_composite(tl)
    return im


def particles(base, i, t, n=40):
    se = season_of(i)
    col = SEASONS[se]["particle"]
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    rng = random.Random(i * 101)
    for _ in range(n):
        x0, y0 = rng.uniform(0, W), rng.uniform(0, H)
        sp, dr, sz, ph = rng.uniform(60, 140), rng.uniform(-60, 20), rng.uniform(6, 14), rng.uniform(0, 6.28)
        if se == "summer":  # 夏はきらきら光
            x, y = x0, y0
            a = int(120 + 120 * math.sin(t * 3 + ph))
            d.ellipse((x - sz / 2, y - sz / 2, x + sz / 2, y + sz / 2), fill=col + (max(0, a) // 2,))
            continue
        x = (x0 + dr * t + 30 * math.sin(t * 1.5 + ph)) % W
        y = (y0 + sp * t) % H
        if se == "winter":
            d.ellipse((x - sz / 2, y - sz / 2, x + sz / 2, y + sz / 2), fill=col + (220,))
        else:
            ang = t * 2 + ph
            pts = [(x + sz * math.cos(ang + k * math.pi / 2) * (1 if k % 2 == 0 else 0.5),
                    y + sz * math.sin(ang + k * math.pi / 2) * (1 if k % 2 == 0 else 0.5)) for k in range(4)]
            d.polygon(pts, fill=col + (230,))
    base.alpha_composite(lay)


# ---------------------------------------------------------------- map
LAT0, LAT1, LON0, LON1 = 33.55, 35.75, 134.5, 136.65


def proj(lat, lon, x0, y0, w, h):
    return (x0 + (lon - LON0) / (LON1 - LON0) * w, y0 + (LAT1 - lat) / (LAT1 - LAT0) * h)


def draw_map(base, x0, y0, w, h, upto, t_pulse=0.0, line_frac=1.0, labels=False, bg_alpha=225):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    d.rounded_rectangle((x0 - 20, y0 - 20, x0 + w + 20, y0 + h + 20), radius=28, fill=(255, 250, 238, bg_alpha),
                        outline=(150, 110, 70, 255), width=4)
    biwa = [proj(la, lo, x0, y0, w, h) for la, lo in BIWA]
    d.polygon(biwa, fill=(150, 200, 235, 255))
    if labels:
        bx, by = proj(35.25, 136.08, x0, y0, w, h)
        text_c(d, (bx + 40, by), "琵琶湖", font(F_MARU, max(14, w // 26)), (60, 110, 160, 255), "lm")
    pts = [proj(T[6], T[7], x0, y0, w, h) for T in TEMPLES]
    nseg = (len(pts) - 1) * line_frac
    for k in range(len(pts) - 1):
        if k >= nseg:
            break
        p, q = pts[k], pts[k + 1]
        f = min(1.0, nseg - k)
        d.line([p, (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)], fill=(200, 90, 60, 200), width=max(2, w // 120))
    r = max(4, w // 70)
    for k, (x, y) in enumerate(pts):
        if k < upto - 1:
            d.ellipse((x - r, y - r, x + r, y + r), fill=(205, 40, 40, 255))
        elif k == upto - 1:
            rr = r * (1.8 + 0.4 * math.sin(t_pulse * 6))
            d.ellipse((x - rr * 1.8, y - rr * 1.8, x + rr * 1.8, y + rr * 1.8), fill=(255, 200, 60, 120))
            d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=(230, 60, 40, 255), outline=(255, 255, 255, 255), width=3)
        else:
            d.ellipse((x - r * 0.8, y - r * 0.8, x + r * 0.8, y + r * 0.8), fill=(255, 255, 255, 255),
                      outline=(150, 110, 70, 255), width=2)
    if labels:
        fl = font(F_MARU, 20)
        for name, la, lo in (("京都", 35.08, 135.68), ("大阪", 34.70, 135.35), ("奈良", 34.62, 136.0),
                             ("和歌山", 34.05, 135.05), ("兵庫", 35.05, 134.8), ("岐阜", 35.65, 136.35)):
            text_c(d, proj(la, lo, x0, y0, w, h), name, fl, (130, 100, 70, 255))
    base.alpha_composite(lay)


# ---------------------------------------------------------------- goshuin (stamp) strip
@lru_cache(maxsize=None)
def stamp_img(num, size):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((2, 2, size - 3, size - 3), fill=(200, 40, 40, 235), outline=(150, 20, 20, 255), width=3)
    d.ellipse((7, 7, size - 8, size - 8), outline=(255, 220, 210, 255), width=2)
    text_c(d, (size / 2, size / 2 + 1), str(num), font(F_MARU_B, int(size * 0.45)), (255, 255, 255, 255))
    return im


def stamp_strip(base, done, current=None, t=0.0):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    y0, size = 990, 44
    d.rounded_rectangle((70, y0 - 14, W - 70, y0 + size + 14), radius=30, fill=(255, 250, 238, 215))
    text_c(d, (150, y0 + size / 2), "御朱印", font(F_MIN, 30), (150, 40, 30, 255))
    x_start, step = 240, (W - 120 - 240 - size) / 32
    for k in range(33):
        x = x_start + k * step
        if k < done:
            pass
        else:
            d.ellipse((x + 4, y0 + 4, x + size - 4, y0 + size - 4), outline=(200, 170, 140, 255), width=2)
    base.alpha_composite(lay)
    for k in range(min(done, 33)):
        x = x_start + k * step
        sz = size
        if current is not None and k == current - 1:
            p = clamp01((t - 2.0) / 0.35)
            if p <= 0:
                continue
            sz = int(size * (1 + 1.2 * (1 - ease_out(p))))
        im = stamp_img(k + 1, sz)
        paste(base, im, x + size / 2 - sz / 2, y0 + size / 2 - sz / 2)


# ---------------------------------------------------------------- scenes
def blur_fill(img, zoom=1.0):
    bg = img.resize((W, int(img.height * W / img.width))).crop((0, 0, W, H)).filter(ImageFilter.GaussianBlur(30))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (255, 245, 230)), 0.25).convert("RGBA")
    h = int(H * 0.96 * zoom)
    fg = img.resize((int(img.width * h / img.height), h), Image.LANCZOS)
    return bg, fg


@lru_cache(maxsize=None)
def key_art():
    return Image.open(os.path.join(A, "nobu_cream_temple.jpg")).convert("RGB")


def scene_opening(t, dur):
    img = key_art()
    z = 1.0 + 0.04 * t / dur
    bg, fg = blur_fill(img, z)
    base = bg
    fx = W - fg.width - 140
    base.alpha_composite(fg.convert("RGBA"), (int(fx), (H - fg.height) // 2))
    d = ImageDraw.Draw(base)
    a1 = ease_out((t - 0.6) / 1.0)
    a2 = ease_out((t - 1.4) / 1.0)
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle((90, 300, 940, 790), radius=40, fill=(255, 250, 238, int(225 * a1)))
    base.alpha_composite(panel)
    d = ImageDraw.Draw(base)
    if a1 > 0:
        text_c(d, (515 - 40 * (1 - a1), 390), "nobu と クリームくんの", font(F_MARU_B, 56),
               (90, 60, 40, int(255 * a1)))
    if a2 > 0:
        text_c(d, (515, 520 + 30 * (1 - a2)), "西国三十三所", font(F_MIN, 110), (170, 40, 30, int(255 * a2)),
               stroke=3, stroke_fill=(255, 255, 255, int(255 * a2)))
        text_c(d, (515, 660 + 30 * (1 - a2)), "巡 礼 の 旅", font(F_MIN, 80), (90, 60, 40, int(255 * a2)))
    a3 = ease_out((t - 2.6) / 0.8)
    if a3 > 0:
        text_c(d, (515, 745), "第一番 青岸渡寺 から 第三十三番 華厳寺 まで", font(F_MARU, 30), (120, 90, 60, int(255 * a3)))
    return base


@lru_cache(maxsize=None)
def intro_bg():
    im = vgrad(W, H, (255, 236, 210), (255, 210, 200))
    d = ImageDraw.Draw(im)
    rng = random.Random(5)
    for _ in range(40):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(10, 40)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 60))
    return im


def scene_intro(t, dur):
    base = intro_bg().copy()
    d = ImageDraw.Draw(base)
    text_c(d, (W / 2, 120), "きょうの なかまたち", font(F_MARU_B, 64), (150, 70, 40))
    n = nobu_img(620)
    c = cream_img(520)
    pn = ease_back((t - 0.3) / 0.7)
    pc = ease_back((t - 1.1) / 0.7)
    gy = 930
    if pn > 0:
        paste(base, shadow(int(n.width * 0.8)), 520 - n.width * 0.4, gy - 15)
        paste(base, n, 520 - n.width / 2, gy - n.height + (1 - pn) * 400 + math.sin(t * 2) * 4, min(1, pn))
    if pc > 0:
        paste(base, shadow(int(c.width * 0.8)), 1400 - c.width * 0.4, gy - 15)
        paste(base, c, 1400 - c.width / 2, gy - c.height + (1 - pc) * 400 + math.sin(t * 2.4 + 1) * 4, min(1, pc))
    an = ease_out((t - 1.0) / 0.5)
    ac = ease_out((t - 1.8) / 0.5)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    if an > 0:
        ld.rounded_rectangle((330, 950, 710, 1040), radius=45, fill=(60, 120, 210, int(255 * an)))
        text_c(ld, (520, 995), "nobu", font(F_MARU_B, 58), (255, 255, 255, int(255 * an)))
    if ac > 0:
        ld.rounded_rectangle((1180, 950, 1620, 1040), radius=45, fill=(225, 150, 70, int(255 * ac)))
        text_c(ld, (1400, 995), "クリームくん", font(F_MARU_B, 54), (255, 255, 255, int(255 * ac)))
    base.alpha_composite(lay)
    if t > 2.6:
        bubble(base, 640, 330, "いってきまーす！", font(F_MARU_B, 40), (t - 2.6) / 0.4)
    if t > 3.2:
        bubble(base, 1560, 400, "ワン！", font(F_MARU_B, 44), (t - 3.2) / 0.4)
    return base


@lru_cache(maxsize=None)
def map_bg():
    im = vgrad(W, H, (240, 228, 200), (225, 210, 180))
    return im


def scene_map(t, dur):
    base = map_bg().copy()
    d = ImageDraw.Draw(base)
    text_c(d, (480, 260), "めぐるルート", font(F_MARU_B, 70), (150, 70, 40))
    a = ease_out((t - 0.5) / 0.6)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    for k, s in enumerate(("2府5県にまたがる", "33か所の観音さまを", "てくてくお参り！")):
        ak = ease_out((t - 0.6 - k * 0.5) / 0.6)
        text_c(ld, (480, 420 + k * 90), s, font(F_MARU, 50), (90, 60, 40, int(255 * ak)))
    base.alpha_composite(lay)
    draw_map(base, 1000, 90, 820, 840, 0, line_frac=clamp01((t - 0.4) / (dur - 1.4)), labels=True)
    n = nobu_img(230)
    c = cream_img(180)
    paste(base, n, 300, 1010 - n.height)
    paste(base, c, 520, 1010 - c.height + math.sin(t * 3) * 3)
    return base


SCENE_T = 3.6


def scene_temple(i, t, dur):
    num, name, yomi, loc, honzon, msg, lat, lon, kind = TEMPLES[i]
    base = temple_bg(i).copy()
    particles(base, i, t + i * 3)
    # キャラクター
    walk = clamp01(t / 1.1)
    hop = clamp01((t - 2.0) / 0.45) if num == 33 or num % 5 == 0 else 0
    nx, cx2, n, c = draw_duo(base, 1080, 965, t, walk_in=walk, scale=0.85, hop=hop if hop < 1 else 0)
    # テキストパネル
    a = ease_out((t - 0.15) / 0.5)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    px = 70 - 60 * (1 - a)
    d.rounded_rectangle((px, 70, px + 680, 600), radius=36, fill=(255, 250, 238, int(232 * a)),
                        outline=(160, 110, 70, int(255 * a)), width=4)
    al = int(255 * a)
    d.rounded_rectangle((px + 40, 105, px + 300, 185), radius=20, fill=(180, 45, 35, al))
    text_c(d, (px + 170, 145), f"第{kansuji(num)}番", font(F_MIN, 52), (255, 255, 255, al))
    text_c(d, (px + 330, 145), SEASONS[season_of(i)]["name"], font(F_MIN, 40), (160, 110, 70, al), "lm")
    nf = font(F_MIN, 96 if len(name) <= 4 else (78 if len(name) <= 6 else 64))
    text_c(d, (px + 40, 280), name, nf, (60, 40, 30, al), "lm")
    text_c(d, (px + 44, 360), yomi, font(F_MARU, 34), (150, 110, 80, al), "lm")
    d.line([(px + 40, 405), (px + 640, 405)], fill=(200, 170, 130, al), width=3)
    text_c(d, (px + 40, 455), "所在地", font(F_MARU_B, 30), (180, 45, 35, al), "lm")
    text_c(d, (px + 170, 455), loc, font(F_MARU, 36), (70, 50, 35, al), "lm")
    text_c(d, (px + 40, 530), "ご本尊", font(F_MARU_B, 30), (180, 45, 35, al), "lm")
    text_c(d, (px + 170, 530), honzon, font(F_MARU, 40), (70, 50, 35, al), "lm")
    base.alpha_composite(lay)
    # 吹き出し
    if t > 1.2:
        bubble(base, nx + n.width * 0.4, 965 - n.height - 20, msg, font(F_MARU_B, 38), (t - 1.2) / 0.35)
    if t > 1.9 and num % 3 == 1:
        bubble(base, cx2 + c.width * 0.6, 965 - c.height - 10, "ワン！", font(F_MARU_B, 34), (t - 1.9) / 0.35)
    # 地図と御朱印
    draw_map(base, 1630, 70, 230, 236, num, t_pulse=t, bg_alpha=210)
    stamp_strip(base, num if t > 2.0 else num - 1, current=num, t=t)
    return base


def scene_stamps(t, dur):
    base = vgrad(W, H, (250, 240, 220), (240, 225, 200))
    d = ImageDraw.Draw(base)
    text_c(d, (W / 2, 120), "33か所の御朱印、ぜんぶそろったよ！", font(F_MARU_B, 60), (150, 60, 40))
    cols, size, gap = 11, 120, 30
    x0 = (W - (cols * size + (cols - 1) * gap)) / 2
    for k in range(33):
        p = clamp01((t - 0.3 - k * 0.06) / 0.3)
        if p <= 0:
            continue
        r, cc = divmod(k, cols)
        sz = int(size * (1 + 0.8 * (1 - ease_out(p))))
        x = x0 + cc * (size + gap) + size / 2
        y = 290 + r * (size + 60) + size / 2
        paste(base, stamp_img(k + 1, sz), x - sz / 2, y - sz / 2, p)
        text_c(d, (x, y + size / 2 + 24), TEMPLES[k][1][:5], font(F_MARU, 20), (110, 80, 50))
    if t > 3.0:
        bubble(base, W / 2, 1010, "満願だワン！", font(F_MARU_B, 46), (t - 3.0) / 0.4)
    return base


def scene_ending(t, dur):
    img = key_art()
    bg, fg = blur_fill(img, 1.0 + 0.03 * t / dur)
    base = bg
    base.alpha_composite(fg.convert("RGBA"), (140, (H - fg.height) // 2))
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    a = ease_out((t - 0.4) / 0.8)
    ld.rounded_rectangle((990, 260, 1830, 820), radius=40, fill=(255, 250, 238, int(230 * a)))
    al = int(255 * a)
    text_c(ld, (1410, 400), "満願成就", font(F_MIN, 130), (180, 40, 30, al))
    text_c(ld, (1410, 560), "おつかれさま！", font(F_MARU_B, 64), (90, 60, 40, al))
    a2 = ease_out((t - 1.6) / 0.8)
    text_c(ld, (1410, 680), "nobu ＆ クリームくん", font(F_MARU_B, 52), (60, 110, 190, int(255 * a2)))
    base.alpha_composite(lay)
    if t > dur - 1.0:
        k = clamp01((t - (dur - 1.0)) / 1.0)
        base.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, int(255 * k))))
    return base


# ---------------------------------------------------------------- timeline
def build_timeline():
    tl = [("opening", 6.0, scene_opening), ("intro", 5.0, scene_intro), ("map", 5.0, scene_map)]
    for i in range(33):
        tl.append((f"t{i + 1}", SCENE_T, (lambda i: lambda t, d: scene_temple(i, t, d))(i)))
    tl.append(("stamps", 5.5, scene_stamps))
    tl.append(("ending", 6.5, scene_ending))
    return tl


TIMELINE = build_timeline()
XF = 0.4  # クロスフェード秒数
STARTS = []
_acc = 0.0
for _n, _d, _f in TIMELINE:
    STARTS.append(_acc)
    _acc += _d - XF
TOTAL = _acc + XF


def render_frame(fi):
    t = fi / FPS
    idx = max(k for k, s in enumerate(STARTS) if s <= t)
    name, dur, fn = TIMELINE[idx]
    lt = t - STARTS[idx]
    im = fn(lt, dur).convert("RGB")
    if idx > 0 and lt < XF:
        pn, pd, pf = TIMELINE[idx - 1]
        prev = pf(pd - XF + lt, pd).convert("RGB")
        im = Image.blend(prev, im, lt / XF)
    return im.tobytes()


# ---------------------------------------------------------------- music
def synth_music(path, total, temple_hits):
    sr = 44100
    n = int(total * sr) + sr
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(1)

    def pluck(freq, dur, amp):
        m = int(sr * dur)
        p = max(2, int(sr / freq))
        buf = rng.uniform(-1, 1, p).astype(np.float32)
        y = np.zeros(m, np.float32)
        for k in range(m):
            y[k] = buf[k % p]
            buf[k % p] = 0.5 * (buf[k % p] + buf[(k + 1) % p]) * 0.996
        return y * amp

    def bell(freq, dur, amp):
        tt = np.arange(int(sr * dur)) / sr
        y = sum(a * np.sin(2 * np.pi * freq * r * tt) * np.exp(-tt * dc)
                for r, a, dc in ((1, 1, 1.2), (2.76, 0.5, 2.5), (5.4, 0.25, 4), (1.003, 0.6, 1.0)))
        return (y * amp).astype(np.float32)

    def add(sig, t0):
        i0 = int(t0 * sr)
        i1 = min(n, i0 + len(sig))
        out[i0:i1] += sig[: i1 - i0]

    # 陽音階 (D E G A B) のゆったりした琴風メロディ
    base = 293.66
    scale = [0, 2, 5, 7, 9, 12, 14, 17, 19, 21]
    notes = {s: base * 2 ** (s / 12) for s in scale}
    phrase = [5, 7, 9, 7, 5, 2, 0, 2, 5, 7, 12, 9, 7, 5, 7, None,
              9, 12, 14, 12, 9, 7, 5, 7, 9, 7, 5, 2, 0, 2, 0, None]
    beat = 60 / 96
    cache = {}
    t = 0.0
    k = 0
    while t < total - 2:
        s = phrase[k % len(phrase)]
        if s is not None:
            if s not in cache:
                cache[s] = pluck(notes[s], 1.6, 0.22)
            add(cache[s], t)
        if k % 4 == 0:  # 低音
            root = [0, -5, -7, -5][(k // 16) % 4]
            key = ("b", root)
            if key not in cache:
                cache[key] = pluck(base / 2 * 2 ** (root / 12), 2.4, 0.18)
            add(cache[key], t)
        t += beat / 2 if k % 8 in (2, 3) else beat
        k += 1
    rin = bell(880, 3.5, 0.18)
    for th in temple_hits:
        add(rin, th)
    # フェード
    env = np.ones(n, np.float32)
    fi, fo = int(1.5 * sr), int(3 * sr)
    env[:fi] = np.linspace(0, 1, fi)
    end = int(total * sr)
    env[end - fo:end] = np.linspace(1, 0, fo)
    env[end:] = 0
    out *= env
    out /= max(1e-6, np.abs(out).max()) / 0.8
    st = np.stack([out, np.roll(out, 300) * 0.9], 1)
    pcm = (st * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def main():
    os.makedirs(OUT, exist_ok=True)
    hits = [STARTS[k] + 2.0 for k, (nm, _, _) in enumerate(TIMELINE) if nm.startswith("t")]
    wav = os.path.join(OUT, "bgm.wav")
    synth_music(wav, TOTAL, hits)
    frames = range(int(TOTAL * FPS))
    if PREVIEW:
        for nm, sec in (("opening", 4.5), ("intro", 9), ("map", 14), ("t1", STARTS[3] + 2.6), ("t16", STARTS[18] + 2.6),
                        ("t30", STARTS[32] + 2.6), ("t33", STARTS[35] + 2.6), ("stamps", STARTS[36] + 4.5),
                        ("ending", STARTS[37] + 3)):
            Image.frombytes("RGB", (W, H), render_frame(int(sec * FPS))).save(os.path.join(OUT, f"preview_{nm}.jpg"), quality=85)
        print("preview done, total sec", TOTAL)
        return
    mp4 = os.path.join(OUT, "saigoku_nobu_cream.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav,
                           "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", mp4],
                          stdin=subprocess.PIPE)
    with Pool(os.cpu_count()) as pool:
        for k, b in enumerate(pool.imap(render_frame, frames, chunksize=8)):
            ff.stdin.write(b)
            if k % 300 == 0:
                print(f"{k}/{len(frames)}", flush=True)
    ff.stdin.close()
    ff.wait()
    print("done:", mp4, f"{TOTAL:.1f}s")


if __name__ == "__main__":
    main()
