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
def load_cut(name):
    """透過画像を読み込み、ほぼ透明なゴミを消して余白を詰める"""
    im = Image.open(os.path.join(A, name)).convert("RGBA")
    al = im.getchannel("A").point(lambda v: 0 if v < 12 else v)
    im.putalpha(al)
    return im.crop(al.point(lambda v: 255 if v > 40 else 0).getbbox())


@lru_cache(maxsize=None)
def nobu_img(h=380):
    im = load_cut("cut_nobu_full.png")
    return im.resize((int(im.width * h / im.height), h), Image.LANCZOS)


@lru_cache(maxsize=None)
def cream_img(h=300):
    im = load_cut("cut_cream_full.png")
    return im.resize((int(im.width * h / im.height), h), Image.LANCZOS)


def shadow(w):
    s = Image.new("RGBA", (w, w // 4), (0, 0, 0, 0))
    ImageDraw.Draw(s).ellipse((0, 0, w - 1, w // 4 - 1), fill=(0, 0, 0, 70))
    return s.filter(ImageFilter.GaussianBlur(6))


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


# 章分け: 春 1〜9番 / 夏 10〜19番 / 秋 20〜27番 / 冬 28〜33番
CHAPTERS = [("spring", 1, 9, "和歌山・大阪・奈良"), ("summer", 10, 19, "宇治・大津・京都"),
            ("autumn", 20, 27, "京都・大阪・兵庫"), ("winter", 28, 33, "丹後・琵琶湖・岐阜")]


def season_of(i):
    n = i + 1
    for se, a, b, _ in CHAPTERS:
        if a <= n <= b:
            return se
    return "winter"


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
def temple_bg(i, evening=False):
    num, name, yomi, loc, honzon, msg, lat, lon, kind = TEMPLES[i]
    se = season_of(i)
    S = dict(SEASONS[se])
    if evening:
        S["sky"] = ((50, 45, 110), (250, 150, 110))
        S["mt"] = ((60, 50, 80), (120, 90, 120))
    rng = np.random.default_rng(num * 7 + 3)
    im = vgrad(W, H, *S["sky"])
    if evening:  # まんまるお月さま
        gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(gl).ellipse((980, 90, 1220, 330), fill=(255, 240, 200, 120))
        im.alpha_composite(gl.filter(ImageFilter.GaussianBlur(30)))
        ImageDraw.Draw(im).ellipse((1030, 140, 1170, 280), fill=(255, 248, 215))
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


def stamp_strip(base, done, pops=(), t=0.0):
    """done 番までは押印済み。pops=[(番号, 押す時刻)] はその時刻にポンと押される"""
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    y0, size = 990, 44
    d.rounded_rectangle((70, y0 - 14, W - 70, y0 + size + 14), radius=30, fill=(255, 250, 238, 215))
    text_c(d, (150, y0 + size / 2), "御朱印", font(F_MIN, 30), (150, 40, 30, 255))
    x_start, step = 240, (W - 120 - 240 - size) / 32
    for k in range(33):
        x = x_start + k * step
        if k >= done:
            d.ellipse((x + 4, y0 + 4, x + size - 4, y0 + size - 4), outline=(200, 170, 140, 255), width=2)
    base.alpha_composite(lay)
    items = [(k, 1.0) for k in range(min(done, 33))]
    items += [(n - 1, clamp01((t - tp) / 0.35)) for n, tp in pops if t >= tp]
    for k, p in items:
        x = x_start + k * step
        sz = int(size * (1 + 1.4 * (1 - ease_out(p))))
        paste(base, stamp_img(k + 1, sz), x + size / 2 - sz / 2, y0 + size / 2 - sz / 2)



# ---------------------------------------------------------------- effects
def heart(d, x, y, s, col=(255, 110, 150, 255)):
    d.ellipse((x - s, y - s * 0.6, x, y + s * 0.4), fill=col)
    d.ellipse((x, y - s * 0.6, x + s, y + s * 0.4), fill=col)
    d.polygon([(x - s * 0.97, y), (x + s * 0.97, y), (x, y + s * 1.1)], fill=col)


def sparkle(d, x, y, s, col=(255, 230, 120, 255)):
    pts = []
    for k in range(8):
        r = s if k % 2 == 0 else s * 0.28
        a = k * math.pi / 4
        pts.append((x + r * math.cos(a), y + r * math.sin(a)))
    d.polygon(pts, fill=col)


def drop(d, x, y, s, col=(120, 190, 255, 255)):
    d.ellipse((x - s * 0.6, y, x + s * 0.6, y + s * 1.2), fill=col)
    d.polygon([(x - s * 0.55, y + s * 0.45), (x + s * 0.55, y + s * 0.45), (x, y - s * 0.6)], fill=col)


def effect(base, kind, x, y, t, t0=1.2):
    """キャラの頭のあたり (x, y) にエフェクトを出す"""
    if kind is None or t < t0:
        return
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    tt = t - t0
    for k in range(5):
        ph = (tt * 0.9 + k / 5) % 1.0
        a = int(255 * min(1, (1 - ph) * 2) * min(1, ph * 6))
        ox = math.sin(k * 2.1 + tt * 2) * 70
        if kind == "hearts":
            heart(d, x + ox, y - ph * 200, 18 + k % 3 * 5, (255, 110, 150, a))
        elif kind == "sparkles":
            sparkle(d, x + math.cos(k * 1.3) * 160, y + math.sin(k * 1.7) * 120 - 40, 16 + 10 * abs(math.sin(tt * 5 + k)),
                    (255, 225, 110, a))
        elif kind == "notes":
            text_c(d, (x + ox, y - ph * 220), "♪" if k % 2 else "♫", font(F_MARU_B, 46 + k % 3 * 8), (90, 120, 220, a))
        elif kind == "sweat" and k < 3:
            drop(d, x + (k - 1) * 70, y + ph * 90 - 30, 14, (120, 190, 255, a))
        elif kind == "zzz" and k < 3:
            text_c(d, (x + 40 + ph * 90 + k * 10, y - ph * 160), "Z", font(F_MARU_B, 34 + k * 12), (110, 110, 190, a))
    base.alpha_composite(lay)


def confetti(base, t, n=90):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    rng = random.Random(33)
    cols = [(240, 80, 80), (255, 200, 60), (80, 170, 240), (120, 210, 120), (240, 130, 220)]
    for _ in range(n):
        x0, sp, ph, c = rng.uniform(0, W), rng.uniform(250, 450), rng.uniform(0, 6.28), rng.choice(cols)
        y = -40 + sp * t - rng.uniform(0, 500)
        if y < -40 or y > H:
            continue
        x = x0 + 40 * math.sin(t * 3 + ph)
        w = 14 * abs(math.cos(t * 6 + ph)) + 3
        d.rectangle((x - w, y - 9, x + w, y + 9), fill=c + (240,))
    base.alpha_composite(lay)


# ---------------------------------------------------------------- decorations
def deco_wisteria(base, t):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    d.rectangle((0, 0, W, 40), fill=(110, 80, 50, 255))
    rng = random.Random(5)
    for k in range(26):
        x = 40 + k * 74 + rng.uniform(-15, 15)
        ln = rng.uniform(160, 300)
        sway = math.sin(t * 1.6 + k) * 10
        for j in range(14):
            f = j / 13
            yy = 30 + f * ln
            r = 26 * (1 - f * 0.7)
            c = lerp_c((170, 120, 220), (230, 200, 250), f)
            d.ellipse((x + sway * f - r, yy - r * 0.8, x + sway * f + r, yy + r * 0.8), fill=c + (235,))
    base.alpha_composite(lay)


def deco_hydrangea(base, t):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    rng = random.Random(10)
    for bx in (640, 760, 1560, 1700, 1840):
        for _ in range(3):
            lx, ly = bx + rng.uniform(-70, 70), 960 + rng.uniform(-20, 20)
            d.ellipse((lx - 70, ly - 35, lx + 70, ly + 35), fill=(60, 130, 70, 255))
        for _ in range(3):
            cx, cy = bx + rng.uniform(-60, 60), 900 + rng.uniform(-30, 20)
            base_c = rng.choice([(110, 140, 230), (170, 120, 220), (230, 140, 190)])
            for _ in range(30):
                a, r = rng.uniform(0, 6.28), rng.uniform(0, 45)
                px, py = cx + r * math.cos(a), cy + r * math.sin(a) * 0.8
                c = lerp_c(base_c, (255, 255, 255), rng.uniform(0, 0.35))
                d.ellipse((px - 9, py - 9, px + 9, py + 9), fill=c + (255,))
    base.alpha_composite(lay)


def deco_turtle(base, t):
    x = 1950 - min(t, 3.6) * 110
    y = 975
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    step = math.sin(t * 6) * 8
    for lx, ph in ((-45, 0), (40, 3.14)):
        d.ellipse((x + lx - 16, y - 30 + math.sin(t * 6 + ph) * 4, x + lx + 16, y - 2), fill=(120, 170, 90, 255))
    d.ellipse((x - 105, y - 45, x - 55, y - 5 + step * 0.2), fill=(130, 180, 100, 255))  # 頭
    d.ellipse((x - 93, y - 35, x - 83, y - 25), fill=(30, 30, 30, 255))
    d.chord((x - 75, y - 105, x + 75, y + 15), 180, 360, fill=(70, 130, 70, 255), outline=(40, 90, 40, 255), width=4)
    for k in range(-1, 2):
        d.regular_polygon((x + k * 40, y - 62, 18), 6, fill=(95, 160, 85, 255))
    base.alpha_composite(lay)


def deco_daruma(base, t):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    rng = random.Random(23)
    spots = [(rng.uniform(620, 1880), rng.uniform(860, 975)) for _ in range(18)]
    spots.sort(key=lambda p: p[1])
    for k, (x, y) in enumerate(spots):
        p = ease_back((t - 0.8 - k * 0.12) / 0.4)
        if p <= 0:
            continue
        s = (26 + (y - 860) / 5) * p
        d.ellipse((x - s, y - s * 2.1, x + s, y), fill=(205, 35, 35, 255), outline=(150, 20, 20, 255), width=2)
        d.ellipse((x - s * 0.6, y - s * 1.75, x + s * 0.6, y - s * 0.95), fill=(255, 240, 225, 255))
        d.ellipse((x - s * 0.35, y - s * 1.45, x - s * 0.12, y - s * 1.22), fill=(20, 20, 20, 255))
        if k % 3 == 0:  # 勝った！で両目
            d.ellipse((x + s * 0.12, y - s * 1.45, x + s * 0.35, y - s * 1.22), fill=(20, 20, 20, 255))
        d.ellipse((x - s * 0.25, y - s * 0.75, x + s * 0.25, y - s * 0.45), fill=(255, 200, 60, 255))
    base.alpha_composite(lay)


# ---------------------------------------------------------------- characters (actions)
def put_char(base, im, x, ground, bob=0.0, rot=0.0, flip=False, shadow_on=True):
    if flip:
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if shadow_on:
        sh = shadow(int(im.width * 0.9))
        paste(base, sh, x + im.width * 0.05, ground - sh.height // 2)
    if rot:
        r = im.rotate(rot, resample=Image.BICUBIC, expand=True)
        cx, cy = x + im.width / 2, ground - bob - im.height / 2
        paste(base, r, cx - r.width / 2, cy - r.height / 2)
    else:
        paste(base, im, x, ground - im.height - bob)


def duo(base, t, cx=1080, ground=975, scale=0.85, enter="right", action=None, speed=1.0):
    """歩いて登場 → アクション。返り値: (nobu の頭の位置, クリームくんの頭の位置)"""
    n = nobu_img(int(470 * scale))
    c = cream_img(int(330 * scale))
    T = 1.1 / speed
    walk = clamp01(t / T)
    walking = walk < 1
    sign = 1 if enter == "right" else -1
    off = sign * (1 - ease_out(walk)) * 800
    fq = 9 * speed
    bn = abs(math.sin(t * fq)) * 16 * scale if walking else math.sin(t * 2.2) * 3 * scale
    bc = abs(math.sin(t * fq + 1.2)) * 14 * scale if walking else math.sin(t * 2.6 + 1) * 3 * scale
    rot_n = rot_c = 0.0
    flip_c = False
    cxo = 0.0
    ta = t - T
    if action == "jump" and ta > 0:
        for st in (0.3, 0.9):
            p = clamp01((ta - st) / 0.45)
            if 0 < p < 1:
                h = math.sin(p * math.pi) * 90 * scale
                bn += h
                bc += h * 0.9
    elif action == "bow" and ta > 0:
        p = clamp01((ta - 0.2) / 1.2)
        rot_n = -math.sin(p * math.pi) * 14
    elif action == "wag" and ta > 0:
        rot_c = math.sin(ta * 14) * 6
    elif action == "spin" and ta > 0:
        flip_c = int(ta / 0.25) % 2 == 1 and ta < 1.5
        p = clamp01((ta - 0.2) / 1.2)
        bc += abs(math.sin(p * math.pi * 3)) * 40 * scale
    elif action == "run" and ta > 0:
        p = clamp01((ta - 0.2) / 1.8)
        cxo = math.sin(p * math.pi) * 520 * scale
        if 0 < p < 1:
            bc += abs(math.sin(ta * 14)) * 18 * scale
            flip_c = p > 0.5
    elif action == "sleep" and ta > 0:
        rot_c = -6 if ta > 0.4 else 0
    gap = int(40 * scale)
    nx = cx - n.width - gap // 2 + off
    cx2 = cx + gap // 2 + off + cxo
    put_char(base, n, nx, ground, bn, rot_n)
    put_char(base, c, cx2, ground, bc, rot_c, flip_c)
    return (nx + n.width * 0.45, ground - n.height - bn), (cx2 + c.width * 0.5, ground - c.height - bc), n, c


def camera(img, z, fx, fy):
    if z <= 1.001:
        return img
    w, h = W / z, H / z
    x0 = min(max(fx - w / 2, 0), W - w)
    y0 = min(max(fy - h / 2, 0), H - h)
    return img.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + w, y0 + h))


def cam_path(t, dur, z0, z1, f0, f1, ramp=2.2):
    p = ease_out(t / ramp) if ramp else 1
    return z0 + (z1 - z0) * p, f0[0] + (f1[0] - f0[0]) * p, f0[1] + (f1[1] - f0[1]) * p


# ---------------------------------------------------------------- UI
def info_panel(base, i, t, t0=0.15):
    num, name, yomi, loc, honzon, msg, lat, lon, kind = TEMPLES[i]
    a = ease_out((t - t0) / 0.5)
    if a <= 0:
        return
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    px = 70 - 60 * (1 - a)
    al = int(255 * a)
    d.rounded_rectangle((px, 70, px + 680, 600), radius=36, fill=(255, 250, 238, int(232 * a)),
                        outline=(160, 110, 70, al), width=4)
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


def ui(base, num, t, t_stamp, pops=None):
    draw_map(base, 1630, 70, 230, 236, num, t_pulse=t, bg_alpha=210)
    pops = pops if pops is not None else [(num, t_stamp)]
    stamp_strip(base, min(n for n, _ in pops) - 1, pops, t)


def big_text(base, s, t, t0, y=300, size=150, col=(200, 50, 40), dur=1.6):
    p = (t - t0)
    if p < 0 or p > dur:
        return
    sc = ease_back(p / 0.35)
    a = min(1, (dur - p) / 0.4)
    f = font(F_MARU_B, max(8, int(size * sc)))
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    text_c(ImageDraw.Draw(lay), (W / 2 + 150, y), s, f, col + (int(255 * a),), stroke=8,
           stroke_fill=(255, 255, 255, int(255 * a)))
    base.alpha_composite(lay)


# ---------------------------------------------------------------- temple scene types
STYLE = {
    1: dict(dur=4.8, action="bow", fx="sparkles", cam=(1.6, 1.0, (1740, 480), (960, 540)), cream="ワン！"),
    3: dict(enter="left", action="wag", fx="hearts", cream="クンクン…"),
    5: dict(deco="wisteria", action="bow", fx="notes", cream="いいにおい〜"),
    6: dict(action="bow", fx="sparkles"),
    7: dict(enter="left", action="jump", fx="notes", cream="ワンワン！"),
    9: dict(action="bow", cam=(1.0, 1.15, (1250, 640), (1250, 640)), cream=None),
    10: dict(deco="hydrangea", action="wag", fx="hearts", cream="きれいだワン"),
    12: dict(action="sleep", cfx="zzz", cream="すやすや…"),
    13: dict(evening=True, action="bow", fx="sparkles", cream="おつきさま！"),
    15: dict(enter="left", action="bow", fx="sparkles"),
    20: dict(action="run", cream="まつ、ながーい！"),
    21: dict(enter="left", action="wag", fx="hearts", cream="なでなでして〜"),
    22: dict(deco="turtle", action="bow", cream="カメさん？"),
    23: dict(deco="daruma", action="jump", fx="sparkles", cream="かったワン！"),
    24: dict(enter="left", action="wag", fx="hearts"),
    25: dict(action="bow", fx="sweat", cream="ハァハァ"),
    26: dict(dur=4.6, action="bow", cam=(1.9, 1.0, (1350, 260), (960, 540)), cream="たかーい！"),
    27: dict(enter="left", action="spin", fx="notes", particles=130, cream="もみじだワン"),
    29: dict(action="run", cream="ワォーン！"),
    32: dict(enter="left", action="jump", fx="sweat", speed=1.8, cream="いそげ〜！"),
}
STAIRS = {2: 231, 4: None, 8: 399, 11: None, 31: 808}


def scene_std(i, t, dur):
    num = i + 1
    st = STYLE.get(num, {})
    world = temple_bg(i, st.get("evening", False)).copy()
    deco = st.get("deco")
    if deco == "turtle":
        deco_turtle(world, t)
    if deco == "daruma":
        deco_daruma(world, t)
    particles(world, i, t + i * 3, st.get("particles", 40))
    hn, hc, n, c = duo(world, t, enter=st.get("enter", "right"), action=st.get("action"), speed=st.get("speed", 1.0))
    effect(world, st.get("fx"), hn[0], hn[1] + 40, t, 1.3)
    effect(world, st.get("cfx"), hc[0], hc[1] + 20, t, 1.6)
    if deco == "wisteria":
        deco_wisteria(world, t)
    if deco == "hydrangea":
        deco_hydrangea(world, t)
    if t > 1.2:
        bubble(world, hn[0], hn[1] - 20, TEMPLES[i][5], font(F_MARU_B, 38), (t - 1.2) / 0.35)
    cl = st.get("cream", "ワン！" if num % 3 == 1 else None)
    if cl and t > 1.9:
        bubble(world, hc[0] + 40, hc[1] - 10, cl, font(F_MARU_B, 34), (t - 1.9) / 0.35)
    if "cam" in st:
        z0, z1, f0, f1 = st["cam"]
        world = camera(world, *cam_path(t, dur, z0, z1, f0, f1, ramp=dur - 1.2 if z1 > z0 else 2.4))
    info_panel(world, i, t)
    ui(world, num, t, dur - 1.3)
    return world


STAIR = (330, 1040, 1230, 500)


@lru_cache(maxsize=None)
def stairs_bg(i):
    se = season_of(i)
    S = SEASONS[se]
    rng = np.random.default_rng(i)
    im = vgrad(W, H, *S["sky"])
    d = ImageDraw.Draw(im)
    for k in range(2):
        col = lerp_c(S["mt"][1], S["sky"][1], 0.4 - k * 0.2)
        d.polygon(ridge(rng, W, 330 + k * 120, 50) + [(W, H), (0, H)], fill=col)
    hill = lerp_c(S["mt"][0], (90, 70, 50), 0.2) if se != "winter" else (225, 230, 240)
    d.polygon([(0, H), (0, 840), (700, 700), (1250, 500), (W, 470), (W, H)], fill=hill)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    draw_hall(ld, 1300, 505, 0.55, se)
    # 石段
    x0, y0, x1, y1 = STAIR
    n = 26
    for k in range(n):
        f0, f1 = k / n, (k + 1) / n
        ax, ay = x0 + (x1 - x0) * f0, y0 + (y1 - y0) * f0
        bx, by = x0 + (x1 - x0) * f1, y0 + (y1 - y0) * f1
        wv = 130 - 80 * f0
        c = (200 - k % 2 * 18, 192 - k % 2 * 18, 180 - k % 2 * 18)
        ld.polygon([(ax - wv, ay), (ax + wv, ay), (bx + wv * 0.97, by), (bx - wv * 0.97, by)], fill=c + (255,))
        ld.line([(bx - wv, by), (bx + wv, by)], fill=(140, 130, 120, 255), width=3)
    # 灯籠と木
    tc = {"spring": (255, 190, 210), "summer": (60, 140, 70), "autumn": (225, 100, 40), "winter": (245, 248, 252)}[se]
    for k in range(7):
        f = k / 7 + 0.05
        bx, by = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
        for side in (-1, 1):
            tx = bx + side * (230 - 140 * f)
            r = 70 - 40 * f
            ld.rectangle((tx - 5, by - r * 2.2, tx + 5, by), fill=(100, 70, 50, 255))
            ld.ellipse((tx - r, by - r * 3.4, tx + r, by - r * 1.6), fill=tc + (255,))
    im.alpha_composite(lay)
    return im


def scene_stairs(i, t, dur):
    num = i + 1
    steps = STAIRS[num]
    world = stairs_bg(i).copy()
    particles(world, i, t, 30)
    climb = 3.4
    p = clamp01(t / climb)
    x0, y0, x1, y1 = STAIR
    gx, gy = x0 + (x1 - x0) * (0.03 + 0.92 * p), y0 + (y1 - y0) * (0.03 + 0.92 * p)
    sc = 0.66 - 0.22 * p
    n, c = nobu_img(int(470 * sc)), cream_img(int(330 * sc))
    moving = p < 1
    bob = abs(math.sin(t * 10)) * 14 * sc if moving else 0
    put_char(world, c, gx + 10 * sc, gy, abs(math.sin(t * 10 + 1)) * 12 * sc if moving else 0)
    put_char(world, n, gx - n.width - 10 * sc, gy + 30 * sc, bob)
    hx, hy = gx - n.width / 2, gy - n.height
    if moving:
        effect(world, "sweat", hx, hy + 10, t, 0.6)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    if steps:
        cnt = int(steps * ease_out(p) if p < 1 else steps)
        text_c(d, (1500, 720), f"{cnt}段", font(F_MARU_B, 120), (190, 50, 40, 255), stroke=8, stroke_fill=(255, 255, 255, 255))
    else:
        text_c(d, (1450, 720), "けわしい山道…", font(F_MARU_B, 90), (110, 80, 50, 255), stroke=8,
               stroke_fill=(255, 255, 255, 255))
    world.alpha_composite(lay)
    if moving and t > 0.8:
        bubble(world, hx, hy - 10, "ハァ…ハァ…", font(F_MARU_B, 30), (t - 0.8) / 0.3)
    if t > climb:
        big_text(world, "とうちゃく！", t, climb, y=300, size=110, col=(230, 120, 40), dur=1.4)
    if t > climb + 0.5:
        bubble(world, hx, hy - 10, TEMPLES[i][5], font(F_MARU_B, 34), (t - climb - 0.5) / 0.35)
    info_panel(world, i, t, climb - 0.2)
    ui(world, num, t, dur - 1.2)
    return world


@lru_cache(maxsize=None)
def stage_bg():
    i = 15
    im = vgrad(W, H, *SEASONS["summer"]["sky"])
    d = ImageDraw.Draw(im)
    rng = np.random.default_rng(16)
    for k in range(3):
        col = lerp_c((110, 170, 120), (40, 120, 70), k / 2)
        d.polygon(ridge(rng, W, 420 + k * 150, 60) + [(W, H), (0, H)], fill=col)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    wood = (150, 95, 55, 255)
    # 舞台の下の柱組み
    for k in range(9):
        x = 860 + k * 115
        ld.rectangle((x - 12, 600, x + 12, H), fill=wood)
    for y in (720, 840, 960):
        ld.rectangle((840, y - 10, 1820, y + 10), fill=wood)
    ld.rectangle((820, 575, 1840, 615), fill=(170, 120, 70, 255))
    ld.rectangle((820, 545, 1840, 560), fill=(150, 95, 55, 255))
    # 本堂
    ld.rectangle((1380, 330, 1840, 575), fill=(245, 235, 215, 255))
    for k in range(5):
        x = 1380 + k * 115
        ld.rectangle((x - 9, 330, x + 9, 575), fill=(196, 60, 40, 255))
    curve_roof(ld, 1650, 340, 170, 380, 180, (85, 75, 70, 255), lift=24)
    # 手前の木々
    for x in (60, 200, 360, 520, 680):
        for _ in range(6):
            ox, oy, r = rng.uniform(-80, 80), rng.uniform(780, 1000), rng.uniform(60, 100)
            ld.ellipse((x + ox - r, oy - r, x + ox + r, oy + r), fill=lerp_c((50, 130, 70), (30, 90, 50), rng.uniform(0, 1)) + (255,))
    im.alpha_composite(lay)
    return im


def scene_stage(i, t, dur):
    num = i + 1
    world = stage_bg().copy()
    particles(world, i, t, 30)
    hn, hc, n, c = duo(world, t, cx=1150, ground=578, scale=0.6, action="jump")
    effect(world, "sparkles", hn[0], hn[1] + 40, t, 1.4)
    if t > 1.0:
        bubble(world, hn[0], hn[1] - 10, TEMPLES[i][5], font(F_MARU_B, 34), (t - 1.0) / 0.35)
    if t > 1.8:
        bubble(world, hc[0] + 30, hc[1] - 10, "たかーい！", font(F_MARU_B, 32), (t - 1.8) / 0.35)
    world = camera(world, *cam_path(t, dur, 2.0, 1.0, (1150, 480), (960, 540), ramp=2.6))
    info_panel(world, i, t, 1.6)
    ui(world, num, t, dur - 1.3)
    return world


def scene_bell(i, t, dur):
    num = i + 1
    world = vgrad(W, H, (50, 45, 110), (250, 150, 110))
    d = ImageDraw.Draw(world)
    rng = np.random.default_rng(14)
    d.ellipse((1030, 140, 1170, 280), fill=(255, 248, 215))
    for k in range(2):
        d.polygon(ridge(rng, W, 470 + k * 120, 40) + [(W, H), (0, H)], fill=lerp_c((90, 70, 110), (60, 45, 80), k))
    d.rectangle((0, 640, W, 900), fill=(120, 110, 170))  # 琵琶湖
    for k in range(10):
        y = 660 + k * 22
        d.line([(rng.uniform(0, W), y), (rng.uniform(0, W), y)], fill=(200, 160, 170), width=3)
    d.rectangle((0, 900, W, H), fill=(150, 130, 120))
    # 鐘楼
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    ld.rectangle((1210, 860, 1690, 900), fill=(130, 125, 120, 255))
    for x in (1270, 1630):
        ld.rectangle((x - 14, 470, x + 14, 870), fill=(110, 50, 35, 255))
    ld.rectangle((1250, 470, 1650, 500), fill=(110, 50, 35, 255))
    curve_roof(ld, 1450, 480, 330, 300, 90, (50, 45, 60, 255), lift=24)
    world.alpha_composite(lay)
    # 鐘（ゆれる）
    hit = 1.6
    sw = math.sin((t - hit) * 7) * 6 * math.exp(-(t - hit) * 1.2) if t > hit else 0
    bell = Image.new("RGBA", (300, 340), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bell)
    bd.rectangle((140, 0, 160, 40), fill=(80, 70, 50, 255))
    bd.rounded_rectangle((60, 30, 240, 320), radius=70, fill=(95, 85, 60, 255))
    bd.rectangle((50, 290, 250, 325), fill=(85, 75, 55, 255))
    for k in range(3):
        bd.line([(70, 120 + k * 50), (230, 120 + k * 50)], fill=(70, 60, 45, 255), width=4)
    bell = bell.rotate(sw, center=(150, 0), resample=Image.BICUBIC)
    paste(world, bell, 1300, 500)
    # 撞木
    sx = 1180 - (60 * math.sin(clamp01((t - 0.9) / 0.7) * math.pi) if t < hit else 0)
    d = ImageDraw.Draw(world)
    d.rounded_rectangle((sx - 160, 690, sx + 40, 720), radius=12, fill=(150, 110, 70))
    if t > hit:  # 音の波紋
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        for k in range(3):
            r = ((t - hit) * 300 + k * 120) % 600
            a = int(200 * (1 - r / 600))
            ld.ellipse((1450 - r, 670 - r * 0.6, 1450 + r, 670 + r * 0.6), outline=(255, 230, 180, a), width=6)
        world.alpha_composite(lay)
    big_text(world, "ゴーン…", t, hit, y=330, size=140, col=(120, 70, 150), dur=2.2)
    hn, hc, n, c = duo(world, t, cx=980, ground=975, scale=0.8, enter="left", action="bow")
    if t > 2.8:
        bubble(world, hn[0] + 120, hn[1] - 10, TEMPLES[i][5], font(F_MARU_B, 34), (t - 2.8) / 0.35)
    info_panel(world, i, t, 2.6)
    ui(world, num, t, dur - 1.2)
    return world


def scene_boat(i, t, dur):
    num = i + 1
    S = SEASONS["winter"]
    world = vgrad(W, H, *S["sky"])
    d = ImageDraw.Draw(world)
    rng = np.random.default_rng(30)
    d.polygon(ridge(rng, W, 420, 40) + [(W, H), (0, H)], fill=(190, 200, 220))
    d.rectangle((0, 520, W, H), fill=(80, 140, 190))
    # 竹生島
    d.ellipse((1250, 300, 2100, 760), fill=(70, 100, 80))
    d.chord((1250, 330, 2100, 790), 180, 360, fill=(240, 244, 250))
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_hall(ImageDraw.Draw(lay), 1650, 470, 0.32, "winter")
    world.alpha_composite(lay)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    for k in range(26):
        y = 560 + (k * 19) % 480
        x = (k * 337 + t * 60 * (1 + k % 3)) % (W + 200) - 100
        ld.line([(x, y), (x + 90, y)], fill=(190, 225, 245, 200), width=4)
    world.alpha_composite(lay)
    particles(world, i, t, 40)
    # 船
    bx = -300 + 1250 * ease_out(clamp01(t / 3.2))
    rock = math.sin(t * 3) * 8
    by = 900 + rock
    n, c = nobu_img(300), cream_img(210)
    paste(world, n, bx + 120, by - n.height + 60)
    paste(world, c, bx + 300, by - c.height + 40 + math.sin(t * 3 + 1) * 4)
    d = ImageDraw.Draw(world)
    d.polygon([(bx, by), (bx + 560, by), (bx + 500, by + 90), (bx + 60, by + 90)], fill=(150, 90, 50))
    d.rectangle((bx, by - 10, bx + 560, by + 8), fill=(110, 65, 35))
    d.rectangle((bx + 60, by - 230, bx + 70, by), fill=(110, 65, 35))
    d.polygon([(bx + 75, by - 225), (bx + 75, by - 60), (bx + 210, by - 70)], fill=(250, 245, 230))
    if t > 1.0:
        bubble(world, bx + 120 + n.width * 0.45, by - n.height + 40, TEMPLES[i][5], font(F_MARU_B, 34), (t - 1.0) / 0.35)
    if t > 2.0:
        bubble(world, bx + 300 + c.width * 0.5, by - c.height + 20, "ふねだワン！", font(F_MARU_B, 30), (t - 2.0) / 0.35)
    info_panel(world, i, t, 1.5)
    ui(world, num, t, dur - 1.2)
    return world


def scene_matanozoki(i, t, dur):
    num = i + 1
    world = temple_bg(i).copy()
    particles(world, i, t, 50)
    hn, hc, n, c = duo(world, t, enter="left", action=None)
    flip_t = 2.0
    if 1.0 < t < flip_t + 0.2:
        bubble(world, hn[0], hn[1] - 10, "股のぞき してみよう！", font(F_MARU_B, 36), (t - 1.0) / 0.35)
    if t > flip_t:
        ang = 180 * ease_out((t - flip_t) / 0.7)
        world = world.rotate(ang, resample=Image.BICUBIC, fillcolor=(80, 150, 200, 255))
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        a = ease_out((t - flip_t - 0.6) / 0.4)
        if a > 0:
            text_c(ImageDraw.Draw(lay), (1250, 620), "天にかかる橋みたい！", font(F_MARU_B, 80),
                   (40, 90, 160, int(255 * a)), stroke=8, stroke_fill=(255, 255, 255, int(255 * a)))
        world.alpha_composite(lay)
    info_panel(world, i, t)
    ui(world, num, t, dur - 1.3)
    return world


def scene_finale(i, t, dur):
    num = i + 1
    world = temple_bg(i).copy()
    particles(world, i, t, 40)
    hn, hc, n, c = duo(world, t, action="jump")
    if t > 2.2:
        confetti(world, t - 2.2)
    if t > 1.2:
        bubble(world, hn[0], hn[1] - 10, TEMPLES[i][5], font(F_MARU_B, 38), (t - 1.2) / 0.35)
    if t > 1.9:
        bubble(world, hc[0] + 40, hc[1] - 10, "やったワン！", font(F_MARU_B, 34), (t - 1.9) / 0.35)
    info_panel(world, i, t)
    big_text(world, "満願！", t, 2.4, y=330, size=200, col=(210, 40, 40), dur=dur)
    ui(world, num, t, 2.1)
    return world


MONTAGE = [16, 17, 18]  # 第17〜19番（0始まり）


@lru_cache(maxsize=None)
def montage_strip(k):
    i = MONTAGE[k]
    num, name = TEMPLES[i][0], TEMPLES[i][1]
    w = 600
    cols = [((255, 230, 200), (250, 200, 160)), ((210, 235, 255), (170, 210, 245)), ((220, 245, 215), (180, 225, 175))]
    im = vgrad(w, 880, *cols[k])
    d = ImageDraw.Draw(im)
    draw_hall(d, w / 2, 860, 0.62, "summer")
    d.rounded_rectangle((20, 20, 150, 90), radius=16, fill=(180, 45, 35))
    text_c(d, (85, 55), f"{num}番", font(F_MARU_B, 40), (255, 255, 255))
    fs = 92 if len(name) <= 3 else 74
    for j, ch in enumerate(name):
        text_c(d, (w - 90, 80 + j * (fs + 6)), ch, font(F_MIN, fs), (60, 40, 30))
    text_c(d, (25, 110), TEMPLES[i][2], font(F_MARU, 26), (150, 110, 80), "lt")
    return im


def scene_montage(t, dur):
    world = vgrad(W, H, (255, 248, 235), (245, 230, 205))
    d = ImageDraw.Draw(world)
    text_c(d, (W / 2, 52), "京都のまちなかを はしごするよ！", font(F_MARU_B, 54), (150, 70, 40))
    starts = [0.3, 1.4, 2.5]
    for k, st in enumerate(starts):
        p = ease_out((t - st) / 0.5)
        if p <= 0:
            continue
        x = 30 + k * 630
        y = 100 - (1 - p) * 900
        world.alpha_composite(montage_strip(k), (int(x), int(y)))
        if t > st + 0.5:
            i = MONTAGE[k]
            bubble(world, x + 300, 330, TEMPLES[i][5], font(F_MARU_B, 30), (t - st - 0.5) / 0.3)
    # 2人が画面を横切って歩く
    p = t / dur
    gx = -200 + 2300 * p
    n, c = nobu_img(300), cream_img(210)
    bob = abs(math.sin(t * 9)) * 12
    put_char(world, n, gx - n.width, 975, bob)
    put_char(world, c, gx + 20, 975, abs(math.sin(t * 9 + 1)) * 10)
    pops = [(TEMPLES[MONTAGE[k]][0], st + 0.6) for k, st in enumerate(starts)]
    cur = max([n_ for n_, tp in pops if t >= tp] or [pops[0][0]])
    stamp_strip(world, pops[0][0] - 1, pops, t)
    return world


@lru_cache(maxsize=None)
def chapter_bg(se):
    S = SEASONS[se]
    return vgrad(W, H, lerp_c(S["sky"][0], (255, 255, 255), 0.3), S["sky"][1])


def scene_chapter(k, t, dur):
    se, a, b, area = CHAPTERS[k]
    S = SEASONS[se]
    world = chapter_bg(se).copy()
    particles(world, [0, 9, 19, 27][k], t, 110)
    p = ease_back((t - 0.1) / 0.6)
    col = {"spring": (235, 120, 150), "summer": (60, 150, 220), "autumn": (220, 100, 40), "winter": (120, 150, 200)}[se]
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    r = 260 * max(p, 0.01)
    d.ellipse((520 - r, 500 - r, 520 + r, 500 + r), fill=col + (255,), outline=(255, 255, 255, 255), width=10)
    if p > 0.2:
        text_c(d, (520, 490), S["name"], font(F_MIN, int(300 * p)), (255, 255, 255, 255))
    a1 = ease_out((t - 0.5) / 0.5)
    text_c(d, (1250 + 60 * (1 - a1), 330), f"{S['name']}の章", font(F_MIN, 120), (70, 45, 30, int(255 * a1)))
    a2 = ease_out((t - 0.9) / 0.5)
    text_c(d, (1250, 470), area, font(F_MARU_B, 56), (110, 80, 50, int(255 * a2)))
    text_c(d, (1250, 560), f"第{kansuji(a)}番 〜 第{kansuji(b)}番", font(F_MARU, 44), (110, 80, 50, int(255 * a2)))
    world.alpha_composite(lay)
    hn, hc, n, c = duo(world, t, cx=1300, ground=990, scale=0.62, enter="right", action="jump")
    return world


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
    n = nobu_img(700)
    c = cream_img(560)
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
        bubble(base, 800, 330, "いってきまーす！", font(F_MARU_B, 40), (t - 2.6) / 0.4)
    if t > 3.2:
        bubble(base, 1640, 400, "ワン！", font(F_MARU_B, 44), (t - 3.2) / 0.4)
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
    n = nobu_img(300)
    c = cream_img(210)
    paste(base, n, 300, 1010 - n.height)
    paste(base, c, 520, 1010 - c.height + math.sin(t * 3) * 3)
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
def S_(name, dur, fn, trans="fade", events=()):
    return dict(name=name, dur=dur, fn=fn, trans=trans, events=list(events))


def temple_scene(i):
    num = i + 1
    if num in STAIRS:
        d = 5.4
        return S_(f"t{num}", d, lambda t, dd, i=i: scene_stairs(i, t, dd), "wipe", [(d - 1.2, "rin")])
    if num == 14:
        d = 5.2
        return S_("t14", d, lambda t, dd, i=i: scene_bell(i, t, dd), "fade", [(1.6, "gong"), (d - 1.2, "rin")])
    if num == 16:
        d = 5.0
        return S_("t16", d, lambda t, dd, i=i: scene_stage(i, t, dd), "wipe", [(d - 1.3, "rin")])
    if num == 28:
        d = 5.2
        return S_("t28", d, lambda t, dd, i=i: scene_matanozoki(i, t, dd), "fade", [(2.0, "whoosh"), (d - 1.3, "rin")])
    if num == 30:
        d = 5.0
        return S_("t30", d, lambda t, dd, i=i: scene_boat(i, t, dd), "wipe", [(d - 1.2, "rin")])
    if num == 33:
        d = 5.6
        return S_("t33", d, lambda t, dd, i=i: scene_finale(i, t, dd), "fade", [(2.1, "rin"), (2.4, "fanfare")])
    d = STYLE.get(num, {}).get("dur", 3.6)
    return S_(f"t{num}", d, lambda t, dd, i=i: scene_std(i, t, dd), "fade", [(d - 1.3, "rin")])


def build_timeline():
    tl = [S_("opening", 6.0, scene_opening), S_("intro", 5.0, scene_intro), S_("map", 5.0, scene_map)]
    for k, (se, a, b, area) in enumerate(CHAPTERS):
        tl.append(S_(f"chap_{se}", 3.2, lambda t, dd, k=k: scene_chapter(k, t, dd), "iris", [(0.15, "taiko"), (0.5, "taiko")]))
        n = a
        while n <= b:
            if n == MONTAGE[0] + 1:
                tl.append(S_("montage", 5.0, scene_montage, "wipe", [(0.9, "rin"), (2.0, "rin"), (3.1, "rin")]))
                n += len(MONTAGE)
                continue
            tl.append(temple_scene(n - 1))
            n += 1
    tl.append(S_("stamps", 5.5, scene_stamps, "iris"))
    tl.append(S_("ending", 6.5, scene_ending))
    return tl


TIMELINE = build_timeline()
XF = 0.45
STARTS = []
_acc = 0.0
for _s in TIMELINE:
    STARTS.append(_acc)
    _acc += _s["dur"] - XF
TOTAL = _acc + XF

_YY, _XX = np.mgrid[0:H, 0:W]
_RR = np.hypot(_XX - W / 2, _YY - H / 2)


def trans_mask(kind, p):
    if kind == "iris":
        r = ease_out(p) * (math.hypot(W, H) / 2 + 40)
        m = np.clip((r - _RR) / 30 + 0.5, 0, 1)
    else:  # wipe（左から右へ）
        edge = ease_out(p) * (W + 300) - 150
        m = np.clip((edge - _XX) / 150 + 0.5, 0, 1)
    return Image.fromarray((m * 255).astype(np.uint8), "L")


def render_frame(fi):
    t = fi / FPS
    idx = max(k for k, s in enumerate(STARTS) if s <= t)
    sc = TIMELINE[idx]
    lt = t - STARTS[idx]
    im = sc["fn"](lt, sc["dur"]).convert("RGB")
    if idx > 0 and lt < XF:
        pv = TIMELINE[idx - 1]
        prev = pv["fn"](pv["dur"] - XF + lt, pv["dur"]).convert("RGB")
        p = lt / XF
        if sc["trans"] == "fade":
            im = Image.blend(prev, im, p)
        else:
            im = Image.composite(im, prev, trans_mask(sc["trans"], p))
    return im.tobytes()


# ---------------------------------------------------------------- music
def synth_music(path, total, events, sections):
    """events: [(秒, 種類)], sections: [(開始秒, 移調, テンポ倍率)]"""
    sr = 44100
    n = int(total * sr) + sr * 4
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(1)
    cache = {}

    def pluck(freq, dur, amp):
        key = (round(freq, 2), dur, amp)
        if key in cache:
            return cache[key]
        m = int(sr * dur)
        p = max(2, int(sr / freq))
        buf = rng.uniform(-1, 1, p).astype(np.float32)
        y = np.zeros(m, np.float32)
        for k in range(m):
            y[k] = buf[k % p]
            buf[k % p] = 0.5 * (buf[k % p] + buf[(k + 1) % p]) * 0.996
        cache[key] = y * amp
        return cache[key]

    def bell(freq, dur, amp, decay=1.0):
        tt = np.arange(int(sr * dur)) / sr
        y = sum(a * np.sin(2 * np.pi * freq * r * tt) * np.exp(-tt * dc * decay)
                for r, a, dc in ((1, 1, 1.2), (2.76, 0.5, 2.5), (5.4, 0.25, 4), (1.003, 0.6, 1.0)))
        return (y * amp).astype(np.float32)

    def taiko():
        tt = np.arange(int(sr * 0.8)) / sr
        f = 70 * np.exp(-tt * 3) + 45
        y = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-tt * 6)
        y += rng.normal(0, 1, len(tt)) * np.exp(-tt * 40) * 0.3
        return (y * 0.9).astype(np.float32)

    def whoosh():
        tt = np.arange(int(sr * 0.7)) / sr
        y = rng.normal(0, 1, len(tt)) * np.sin(np.pi * tt / 0.7) ** 2
        k = np.ones(40) / 40
        return (np.convolve(y, k, "same") * 0.6).astype(np.float32)

    def add(sig, t0):
        i0 = int(t0 * sr)
        i1 = min(n, i0 + len(sig))
        if i0 < n:
            out[i0:i1] += sig[: i1 - i0]

    base = 293.66  # D
    phrases = [
        [5, 7, 9, 7, 5, 2, 0, 2, 5, 7, 12, 9, 7, 5, 7, None],
        [9, 12, 14, 12, 9, 7, 5, 7, 9, 7, 5, 2, 0, 2, 0, None],
        [12, 14, 12, 9, 7, 9, 12, None, 14, 12, 9, 7, 5, 7, 5, None],
        [0, 2, 5, 7, 9, 7, 5, 2, 5, 7, 9, 12, 9, 7, 5, None],
    ]

    def section_at(t):
        cur = sections[0]
        for s in sections:
            if s[0] <= t:
                cur = s
        return cur

    t, k = 0.0, 0
    while t < total - 2:
        _, tr, tempo = section_at(t)
        beat = 60 / (96 * tempo)
        ph = phrases[(k // 16) % len(phrases)]
        s = ph[k % 16]
        if s is not None:
            add(pluck(base * 2 ** ((s + tr) / 12), 1.6, 0.22), t)
            if tempo > 1.05 and k % 2 == 0:  # 夏はきらきら高音を重ねる
                add(pluck(base * 2 ** ((s + tr + 12) / 12), 0.8, 0.07), t)
        if k % 4 == 0:
            root = [0, -5, -7, -5][(k // 16) % 4]
            add(pluck(base / 2 * 2 ** ((root + tr) / 12), 2.4, 0.18), t)
        t += beat / 2 if k % 8 in (2, 3) else beat
        k += 1
    rin, gong, tk, wh = bell(880, 3.5, 0.18), bell(196, 6, 0.5, 0.35), taiko(), whoosh()
    for te, kind in events:
        if kind == "rin":
            add(rin, te)
        elif kind == "gong":
            add(gong, te)
        elif kind == "taiko":
            add(tk, te)
        elif kind == "whoosh":
            add(wh, te)
        elif kind == "fanfare":
            for j, s in enumerate([0, 5, 7, 12, 14, 19, 24]):
                add(pluck(base * 2 ** (s / 12), 1.8, 0.28), te + j * 0.09)
    env = np.ones(n, np.float32)
    fi, fo = int(1.5 * sr), int(3 * sr)
    env[:fi] = np.linspace(0, 1, fi)
    end = int(total * sr)
    env[end - fo:end] = np.linspace(1, 0, fo)
    env[end:] = 0
    out *= env
    out /= max(1e-6, np.abs(out).max()) / 0.85
    st = np.stack([out, np.roll(out, 300) * 0.9], 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((st * 32767).astype(np.int16).tobytes())


def main():
    os.makedirs(OUT, exist_ok=True)
    events, sections = [], [(0, 0, 1.0)]
    tune = {"chap_spring": (0, 1.0), "chap_summer": (2, 1.12), "chap_autumn": (-2, 0.95), "chap_winter": (-4, 0.88),
            "stamps": (0, 1.05)}
    for st, sc in zip(STARTS, TIMELINE):
        events += [(st + te, kd) for te, kd in sc["events"]]
        if sc["name"] in tune:
            sections.append((st, *tune[sc["name"]]))
    wav = os.path.join(OUT, "bgm.wav")
    synth_music(wav, TOTAL, events, sections)
    names = [s["name"] for s in TIMELINE]
    if PREVIEW:
        want = sys.argv[sys.argv.index("--preview") + 1:] or names
        for nm in want:
            k = names.index(nm)
            sec = STARTS[k] + TIMELINE[k]["dur"] * 0.62
            Image.frombytes("RGB", (W, H), render_frame(int(sec * FPS))).save(os.path.join(OUT, f"preview_{nm}.jpg"), quality=85)
        print("preview done, total sec", round(TOTAL, 1), "scenes", len(TIMELINE))
        return
    mp4 = os.path.join(OUT, "saigoku_nobu_cream.mp4")
    frames = range(int(TOTAL * FPS))
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav,
                           "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", mp4],
                          stdin=subprocess.PIPE)
    with Pool(os.cpu_count()) as pool:
        for k, b in enumerate(pool.imap(render_frame, frames, chunksize=8)):
            ff.stdin.write(b)
            if k % 600 == 0:
                print(f"{k}/{len(frames)}", flush=True)
    ff.stdin.close()
    ff.wait()
    print("done:", mp4, f"{TOTAL:.1f}s")


if __name__ == "__main__":
    main()
