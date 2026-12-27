import sys, os, math, subprocess, wave
import numpy as np
import cv2
from multiprocessing import Pool
from PIL import Image, ImageDraw, ImageFont

cv2.setNumThreads(1)
SRC, SONG, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
WORK = '/tmp/claude-0/s/320237342330/scratchpad/real/'
os.makedirs(WORK, exist_ok=True)
PREVIEW = os.environ.get('PREVIEW')  # comma-separated seconds -> png stills only

WW, WH = 1920, 1080          # world canvas
OW, OH, FPS = 1280, 720, 30  # output
SR = 44100
BPM = 127.98
BEAT = 60 / BPM
INTRO = 3.0
SONG_LEN = 141.35
DUR = INTRO + SONG_LEN + 4.0
NF = int(DUR * FPS)
MUSIC_START = INTRO + 0.085
MUSIC_END = INTRO + 137.6
FEET_Y = 850
JP = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'

# ------------------------------------------------------------------ audio + energy
subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', SONG, '-ac', '2', '-ar', str(SR), WORK + 'song.wav'], check=True)
with wave.open(WORK + 'song.wav') as wf:
    song = np.frombuffer(wf.readframes(wf.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
song_m = song.mean(1)
ENERGY = np.zeros(NF + 1)
spf = SR // FPS
for i in range(len(ENERGY)):
    s0 = int((i / FPS - INTRO) * SR)
    if 0 <= s0 < len(song_m):
        ENERGY[i] = np.sqrt(np.mean(song_m[s0:s0 + spf] ** 2))
ENERGY = np.convolve(ENERGY, np.ones(45) / 45, 'same')
ENERGY /= np.percentile(ENERGY[ENERGY > 0], 90)

if not PREVIEW:
    rng = np.random.default_rng(3)
    n_all = int(DUR * SR)
    mix = np.zeros((n_all, 2), np.float32)

    def cheer(start, length, vol):
        n = int(length * SR)
        out = np.zeros((n, 2), np.float32)
        for ch in range(2):
            noise = rng.normal(0, 1, n)
            noise = np.convolve(noise, np.ones(10) / 10, 'same')
            noise -= np.convolve(noise, np.ones(150) / 150, 'same')
            # crowd "waves" of intensity
            mod = 0.7 + 0.3 * np.convolve(rng.normal(0, 1, n // 2000 + 2), np.ones(3) / 3, 'same')
            mod = np.interp(np.arange(n), np.linspace(0, n, len(mod)), mod)
            out[:, ch] = noise * mod
        x = np.arange(n) / n
        e = np.minimum(1, x * 6) * np.minimum(1, (1 - x) * 3)
        i = int(start * SR)
        m = min(n, n_all - i)
        mix[i:i + m] += (out * e[:, None] * vol)[:m]

    cheer(0.0, INTRO + 3.0, 0.5)
    cheer(INTRO + SONG_LEN - 1.5, 5.5, 0.6)
    i0 = int(INTRO * SR)
    n = min(len(song), n_all - i0)
    mix[i0:i0 + n] += song[:n]
    # gentle "hall" reverb: a few delayed taps
    for d_ms, g in ((37, 0.10), (71, 0.07), (113, 0.05)):
        d = int(SR * d_ms / 1000)
        mix[d:] += mix[:-d] * g
    mix /= max(1.0, np.max(np.abs(mix)) / 0.98)
    mix *= np.clip((DUR - np.arange(n_all) / SR) / 1.0, 0, 1)[:, None]
    with wave.open(WORK + 'audio.wav', 'wb') as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((mix * 32767).astype(np.int16).tobytes())

# ------------------------------------------------------------------ static assets
R = np.random.default_rng(11)

def lin(c):
    return np.array(c, np.float32) / 255.0

PALETTES = [
    [lin((255, 40, 140)), lin((40, 120, 255))],
    [lin((255, 170, 40)), lin((255, 60, 30))],
    [lin((60, 220, 255)), lin((150, 60, 255))],
    [lin((255, 255, 255)), lin((60, 160, 255))],
    [lin((80, 255, 140)), lin((255, 60, 200))],
    [lin((255, 210, 80)), lin((120, 60, 255))],
]
STICK_COLS = [lin(c) for c in [(255, 60, 160), (60, 180, 255), (255, 220, 60), (160, 80, 255), (80, 255, 170), (255, 255, 255)]]

# character: body / rigid mic stand (rod + tripod) / hands on top
src_full = np.asarray(Image.open(SRC).convert('RGBA')).astype(np.float32) / 255
Hs, Ws = src_full.shape[:2]
yy0, xx0 = np.mgrid[0:Hs, 0:Ws].astype(np.float32)
def seg_dist(p, q):
    p = np.array(p, np.float32); q = np.array(q, np.float32); d = q - p
    t = np.clip(((xx0 - p[0]) * d[0] + (yy0 - p[1]) * d[1]) / (d @ d), 0, 1)
    return np.hypot(xx0 - (p[0] + t * d[0]), yy0 - (p[1] + t * d[1]))
ROD_A, ROD_B = (300., 492.), (702., 983.)      # shaft top (at clip) and tripod hub
PIV_SRC = (321., 518.)                           # inside the upper fist
r_, g_, b_ = src_full[..., 0], src_full[..., 1], src_full[..., 2]
lum = src_full[..., :3].mean(2)
skin = (r_ > 0.72) & (r_ - b_ > 0.12) & (g_ > 0.5) & (r_ >= g_) & (src_full[..., 3] > 0.5)
def hand_mask(x0, y0, x1, y1):
    box = (xx0 >= x0) & (xx0 <= x1) & (yy0 >= y0) & (yy0 <= y1)
    sk = (skin & box).astype(np.uint8)
    sk = cv2.morphologyEx(sk, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    near = cv2.dilate(sk, np.ones((7, 7), np.uint8)).astype(bool)
    return (sk.astype(bool) | (near & (lum < 0.45))) & box
HANDS = hand_mask(268, 478, 362, 612) | hand_mask(468, 703, 572, 808)
sd = seg_dist(ROD_A, ROD_B)
shaft = (sd < 15.5) & ~HANDS
trip = (xx0 >= 651) & (xx0 <= 826) & (yy0 >= 930) & (yy0 <= 1095)
for foot in ((648, 1080), (792, 1072), (812, 1002)):
    trip |= seg_dist(ROD_B, foot) < 13
trip &= (src_full[..., 3] > 0.02) & ~(sd < 9)
remove = (shaft | trip) & (src_full[..., 3] > 0.02)
d_ = np.array(ROD_B) - np.array(ROD_A); nrm = np.array([-d_[1], d_[0]]) / np.linalg.norm(d_)
def alpha_at(ox, oy):
    xi = np.clip((xx0 + ox).astype(int), 0, Ws - 1); yi = np.clip((yy0 + oy).astype(int), 0, Hs - 1)
    return src_full[yi, xi, 3]
inside = shaft & (yy0 < 900) & (alpha_at(*(nrm * 22)) > 0.5) & (alpha_at(*(-nrm * 22)) > 0.5)
body = src_full.copy()
inp = cv2.inpaint((body[..., :3] * 255).astype(np.uint8),
                  cv2.dilate(remove.astype(np.uint8), np.ones((5, 5), np.uint8)) * 255, 9, cv2.INPAINT_TELEA)
body[..., :3] = np.where(remove[..., None], inp.astype(np.float32) / 255, body[..., :3])
body[..., 3] = np.where(remove & ~inside, 0, body[..., 3])
# over the clothes: interpolate across the removed band from the cloth on both sides
sgn = (xx0 - ROD_A[0]) * nrm[0] + (yy0 - ROD_A[1]) * nrm[1]
def samp(off):
    xi = np.clip(np.round(xx0 + nrm[0] * (off - sgn)).astype(int), 0, Ws - 1)
    yi = np.clip(np.round(yy0 + nrm[1] * (off - sgn)).astype(int), 0, Hs - 1)
    return src_full[yi, xi, :3]
w_ = ((sgn + 27) / 54).clip(0, 1)[..., None]
fillc = samp(-27) * (1 - w_) + samp(27) * w_
fillc = cv2.GaussianBlur(fillc, (0, 0), 1.2)
band = (sd < 22) & (yy0 < 900) & ~HANDS & (alpha_at(*(nrm * 30)) > 0.5) & (alpha_at(*(-nrm * 30)) > 0.5)
body[..., :3] = np.where(band[..., None], fillc, body[..., :3])
body[..., 3] = np.where(band, 1.0, body[..., 3])
tripod = src_full * trip[..., None]
hands = src_full * HANDS[..., None]
bb = Image.fromarray((src_full * 255).astype(np.uint8)).getbbox()
CHH = 600
SC = CHH / (bb[3] - bb[1])
cw = int((bb[2] - bb[0]) * SC)
M = 170
def prep(arr, premult=False):
    c = arr[bb[1]:bb[3], bb[0]:bb[2]].copy()
    if premult:
        c[..., :3] *= c[..., 3:4]
    c = cv2.resize(c, (cw, CHH), interpolation=cv2.INTER_AREA)
    out = np.zeros((CHH + 2 * M, cw + 2 * M, 4), np.float32)
    out[M:M + CHH, M:M + cw] = c
    return out
def to_pad(pt):
    return ((pt[0] - bb[0]) * SC + M, (pt[1] - bb[1]) * SC + M)
CH_RGBA = prep(body)
TRIPOD = prep(tripod, True)
HANDS_L = prep(hands, True)
PIVOT = to_pad(PIV_SRC)
RA, RB = np.array(to_pad(ROD_A)), np.array(to_pad(ROD_B))
ROD_W = 15.5 * SC
def rod_layer(angle):
    """straight chrome rod (premultiplied RGBA) rotated rigidly about PIVOT, plus the tripod."""
    Mr = cv2.getRotationMatrix2D(PIVOT, angle, 1.0)
    A = Mr @ np.array([RA[0], RA[1], 1.0]); B = Mr @ np.array([RB[0], RB[1], 1.0])
    lay = np.zeros((PH, PW, 4), np.float32)
    d = B - A; ln = np.linalg.norm(d); u = d / ln; n = np.array([-u[1], u[0]])
    sh = 16  # fixed-point subpixel
    def P(p): return (int(round(p[0] * (1 << 4))), int(round(p[1] * (1 << 4))))
    cv2.line(lay, P(A), P(B), (0.10, 0.10, 0.12, 1.0), int(round(ROD_W + 1.5)), cv2.LINE_AA, 4)
    cv2.line(lay, P(A), P(B), (0.62, 0.64, 0.70, 1.0), int(round(ROD_W - 1.5)), cv2.LINE_AA, 4)
    cv2.line(lay, P(A + n * ROD_W * 0.18), P(B + n * ROD_W * 0.18), (0.93, 0.94, 0.97, 1.0), max(1, int(ROD_W * 0.3)), cv2.LINE_AA, 4)
    cv2.line(lay, P(A - n * ROD_W * 0.33), P(B - n * ROD_W * 0.33), (0.42, 0.44, 0.50, 1.0), 1, cv2.LINE_AA, 4)
    # spiral mic cable wrapped around the rod
    step = 9.0
    k = 0.0
    while k < ln - 4:
        p0 = A + u * k + n * ROD_W * 0.42; p1 = A + u * (k + 5) - n * ROD_W * 0.42
        cv2.line(lay, P(p0), P(p1), (0.28, 0.29, 0.33, 1.0), 1, cv2.LINE_AA, 4)
        k += step
    tri = cv2.warpAffine(TRIPOD, Mr, (PW, PH), flags=cv2.INTER_LINEAR)
    lay[..., :3] = lay[..., :3] * (1 - tri[..., 3:4]) + tri[..., :3]
    lay[..., 3:4] = lay[..., 3:4] + tri[..., 3:4] * (1 - lay[..., 3:4])
    return lay
a = CH_RGBA[..., 3]
rimL = np.clip(a - np.roll(a, 12, axis=1), 0, 1)
rimR = np.clip(a - np.roll(a, -12, axis=1), 0, 1)
rimT = np.clip(a - np.roll(a, 10, axis=0), 0, 1)
CH_RIM = cv2.GaussianBlur(np.dstack([rimL, rimR, rimT]), (0, 0), 2.5) * a[..., None]
PH, PW = CH_RGBA.shape[:2]
ROD_REST = rod_layer(0.0)
FEET_PAD = (PW / 2, M + CHH - 8)

# background
yy, xx = np.mgrid[0:WH, 0:WW].astype(np.float32)
BG = np.zeros((WH, WW, 3), np.float32)
BG[:] = (0.010, 0.008, 0.020)
BG += (np.exp(-((yy - 500) / 500) ** 2) * 0.02)[..., None] * lin((60, 40, 120))
# truss + towers
TRUSS_Y = 95
cv2.rectangle(BG, (0, TRUSS_Y), (WW, TRUSS_Y + 30), (0.05, 0.05, 0.055), -1)
for x in range(0, WW, 30):
    cv2.line(BG, (x, TRUSS_Y), (x + 30, TRUSS_Y + 30), (0.09, 0.09, 0.1), 2)
for tx in (405, 1490):
    cv2.rectangle(BG, (tx, TRUSS_Y), (tx + 26, 905), (0.035, 0.035, 0.04), -1)
    for y in range(TRUSS_Y, 905, 26):
        cv2.line(BG, (tx, y), (tx + 26, y + 26), (0.06, 0.06, 0.07), 1)
# LED wall frame
LED = (450, 150, 1470, 690)  # x0,y0,x1,y1
cv2.rectangle(BG, (LED[0] - 8, LED[1] - 8), (LED[2] + 8, LED[3] + 8), (0.02, 0.02, 0.022), -1)
# side screens
SCR = [(40, 300, 390, 497), (1530, 300, 1880, 497)]
for s in SCR:
    cv2.rectangle(BG, (s[0] - 6, s[1] - 6), (s[2] + 6, s[3] + 6), (0.03, 0.03, 0.035), -1)
# stage floor (glossy)
floor = np.clip((yy - 700) / 205, 0, 1) * (yy < 905)
BG += floor[..., None] * 0.02
cv2.rectangle(BG, (0, 905), (WW, 925), (0.02, 0.02, 0.025), -1)
FLOOR = (np.clip((yy - 690) / 40, 0, 1) * (yy < 905)).astype(np.float32)
POOL = np.exp(-(((xx - 960) / 300) ** 2 + ((yy - 860) / 45) ** 2)).astype(np.float32)
LIP_X = np.arange(20, WW, 40)

# side-stand bokeh (two layers for twinkle)
def bokeh_layer(seed):
    r = np.random.default_rng(seed)
    L = np.zeros((WH // 2, WW // 2, 3), np.float32)
    for _ in range(420):
        side = r.random() < 0.5
        x = r.uniform(0, 190) if side else r.uniform(770, 960)
        y = r.uniform(130, 450)
        c = STICK_COLS[r.integers(len(STICK_COLS))] * r.uniform(0.3, 0.9)
        cv2.circle(L, (int(x), int(y)), int(r.uniform(2, 5)), c.tolist(), -1, cv2.LINE_AA)
    L = cv2.GaussianBlur(L, (0, 0), 1.6)
    return cv2.resize(L, (WW, WH))
BOK = [bokeh_layer(1), bokeh_layer(2)]

# LED grid
LED_W, LED_H = LED[2] - LED[0], LED[3] - LED[1]
TILE = 10
g = np.ones((LED_H, LED_W), np.float32)
g[np.arange(LED_H) % TILE >= TILE - 2, :] = 0.25
g[:, np.arange(LED_W) % TILE >= TILE - 2] = 0.25
LED_GRID = g[..., None]
lu, lv = np.meshgrid(np.linspace(0, 1, LED_W // TILE), np.linspace(0, 1, LED_H // TILE))

def text_layer(lines, size_list, w, h, color=(255, 255, 255)):
    im = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(im)
    total = sum(s * 1.25 for s in size_list)
    y = (h - total) / 2
    for txt, s in zip(lines, size_list):
        f = ImageFont.truetype(JP, s)
        bw = d.textbbox((0, 0), txt, font=f)[2]
        d.text(((w - bw) / 2, y), txt, font=f, fill=255)
        y += s * 1.25
    m = np.asarray(im).astype(np.float32) / 255
    glow = cv2.GaussianBlur(m, (0, 0), 12)
    return np.clip(m + glow * 0.8, 0, 1)[..., None]
LED_TITLE = text_layer(['LIVE 2026', '壁を砕いて 明日へ'], [70, 120], LED_W, LED_H)
LED_THANKS = text_layer(['THANK YOU!!', 'ありがとう！'], [140, 90], LED_W, LED_H)

# haze texture (quarter res, tileable-ish by large size)
QW, QH = WW // 4, WH // 4
hz = np.zeros((QH * 2, QW * 2), np.float32)
for s, w8 in ((40, 1.0), (16, 0.6), (6, 0.3)):
    n = R.normal(0, 1, hz.shape).astype(np.float32)
    hz += cv2.GaussianBlur(n, (0, 0), s) * w8 * s
hz = (hz - hz.min()) / (hz.max() - hz.min())
HAZE = np.clip((hz - 0.25) * 1.6, 0, 1)

# moving heads
HEADS = [(300 + i * 189, TRUSS_Y + 34) for i in range(8)]
qy, qx = np.mgrid[0:QH, 0:QW].astype(np.float32)
FALL = [np.exp(-np.hypot(qx - hx / 4, qy - hy / 4) / 170).astype(np.float32) for hx, hy in HEADS]
FS_SRC = [(380, -120), (1540, -120)]
FALL_FS = [np.exp(-np.hypot(qx - x / 4, qy - y / 4) / 400).astype(np.float32) for x, y in FS_SRC]
fl = np.zeros((65, 65), np.float32); fl[32, 32] = 1
FLARE = cv2.GaussianBlur(fl, (0, 0), 5) * 160
streak = np.zeros((65, 65), np.float32); streak[32, :] = 1
FLARE += cv2.GaussianBlur(streak, (0, 0), 1.2) * 1.2 * np.exp(-np.abs(np.arange(65) - 32) / 12)[None, :]
FLARE = np.clip(FLARE, 0, 3)[..., None]

# crowd
CROWD = []
for row, (yb, r, n) in enumerate(((895, 30, 30), (950, 42, 24), (1030, 60, 16))):
    for i in range(n):
        x = (i + R.uniform(-0.3, 0.3) + (0.5 if row % 2 else 0)) * WW / n
        CROWD.append(dict(x=x, y=yb + R.uniform(-8, 8), r=r * R.uniform(0.9, 1.1), ph=R.uniform(0, 6.3),
                          up=R.random(), stick=R.random() < 0.65,
                          col=STICK_COLS[R.integers(len(STICK_COLS))], two=R.random() < 0.3))

# confetti
NC = 320
CF = dict(x=R.uniform(0, WW, NC), y=R.uniform(0, 1300, NC), vy=R.uniform(90, 190, NC), vx=R.uniform(-30, 30, NC),
          ph=R.uniform(0, 6.3, NC), sp=R.uniform(3, 8, NC), col=[STICK_COLS[i] for i in R.integers(0, 5, NC)])

# output-space assets
vy_, vx_ = np.mgrid[0:OH, 0:OW].astype(np.float32)
VIGN = (1 - 0.55 * (((vx_ - OW / 2) / (OW / 2)) ** 2 + ((vy_ - OH / 2) / (OH / 2)) ** 2) ** 1.3).clip(0.2, 1)[..., None]
GRAIN = [R.normal(0, 0.014, (OH, OW, 1)).astype(np.float32) for _ in range(6)]

def overlay_rgba():
    im = Image.new('RGBA', (OW, OH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(JP, 34)
    fs = ImageFont.truetype(JP, 20)
    d.rectangle([40, 590, 560, 668], fill=(0, 0, 0, 150))
    d.rectangle([40, 590, 48, 668], fill=(255, 200, 60, 255))
    d.text((66, 592), '♪ 壁を砕いて 明日へ', font=f, fill=(255, 255, 255, 255))
    d.text((68, 638), 'LIVE PERFORMANCE', font=fs, fill=(220, 220, 220, 255))
    return np.asarray(im).astype(np.float32) / 255
TITLE_OV = overlay_rgba()
live = Image.new('RGBA', (160, 50), (0, 0, 0, 0))
ld = ImageDraw.Draw(live)
ld.ellipse([8, 16, 26, 34], fill=(255, 40, 40, 255))
ld.text((34, 8), 'LIVE', font=ImageFont.truetype(JP, 26), fill=(255, 255, 255, 235))
LIVE_OV = np.asarray(live).astype(np.float32) / 255

# ------------------------------------------------------------------ per-frame helpers
def beat_info(tt):
    if tt < MUSIC_START or tt > MUSIC_END:
        return 0.0, -1
    b = (tt - MUSIC_START) / BEAT
    return b - math.floor(b), int(b)

SHOTS = ['wide', 'close', 'med', 'crowd', 'wide', 'medL', 'close', 'medR']

def camera(tt, bi, char_head):
    if bi < 0:
        if tt < MUSIC_START:
            k = tt / MUSIC_START
            w = 1920 - 160 * k
            return 960, 540 + 20 * k, w, 'wide'
        k = min(1, (tt - MUSIC_END) / 4)
        return 960, 560, 1760 - 200 * k, 'wide'
    seg = bi // 16  # 4 bars
    shot = SHOTS[seg % len(SHOTS)] if seg > 0 else 'wide'
    u = ((tt - MUSIC_START) / BEAT - seg * 16) / 16  # 0..1 inside segment
    shake_x = math.sin(tt * 1.7) * 6 + math.sin(tt * 3.1) * 3
    shake_y = math.cos(tt * 1.3) * 5 + math.sin(tt * 2.7) * 2
    if shot == 'wide':
        return 960, 540, 1900 - 150 * u, shot
    if shot == 'close':
        return 960 + shake_x, char_head + 170 + shake_y, 900 - 80 * u, shot
    if shot == 'med':
        return 960 + shake_x * 0.5, 600, 1300 - 100 * u, shot
    if shot == 'medL':
        return 760 + 200 * u, 600, 1250, shot
    if shot == 'medR':
        return 1160 - 200 * u, 600, 1250, shot
    if shot == 'crowd':
        return 960 + 120 * math.sin(u * 2), 690, 1500, shot
    return 960, 540, 1900, 'wide'


def render(f):
    tt = f / FPS
    ph, bi = beat_info(tt)
    en = float(ENERGY[min(f, NF)])
    active = bi >= 0
    pulse = math.exp(-ph * 5) * min(1.2, en) if active else 0.0
    show = min(1, max(0, (tt - 0.6) / 1.5))
    grp = (bi // 16) if active else 0
    pal = PALETTES[grp % len(PALETTES)] if active else [lin((80, 60, 200)), lin((40, 80, 220))]
    cA, cB = pal
    hype = min(1.2, en) if active else (0.35 if tt < MUSIC_START else 0.6)

    img = BG.copy()
    tw = 0.5 + 0.5 * math.sin(tt * 2.3)
    img += (BOK[0] * tw + BOK[1] * (1 - tw)) * (0.5 + 0.6 * hype) * show

    # LED wall
    if tt < MUSIC_START + 8:
        base = (cA * (1 - lv[..., None]) + cB * lv[..., None]) * 0.25
        led = cv2.resize(base.astype(np.float32), (LED_W, LED_H), interpolation=cv2.INTER_NEAREST)
        k = min(1, max(0, (tt - 0.5) / 1)) * min(1, max(0, (MUSIC_START + 8 - tt) / 1.0))
        led = led + LED_TITLE * k * 0.95
        led *= show
    elif tt > INTRO + SONG_LEN - 3:
        k = min(1, (tt - (INTRO + SONG_LEN - 3)) / 0.8)
        base = (cA * (1 - lv[..., None]) + cB * lv[..., None]) * (0.2 + 0.1 * math.sin(tt * 4))
        led = cv2.resize(base.astype(np.float32), (LED_W, LED_H), interpolation=cv2.INTER_NEAREST)
        led = led * (1 - 0.5 * k) + LED_THANKS * lin((255, 225, 120)) * k
    else:
        wave_ = 0.5 + 0.5 * np.sin(lu * 9 + tt * 1.6 + lv * 3 + math.sin(tt * 0.5) * 2)
        base = cA * (1 - lv[..., None]) + cB * lv[..., None]
        bars = ((np.sin(lu * 25 - tt * 5) > 0.8) * pulse)[..., None]
        mode = grp % 3
        if mode == 1:  # rising equaliser
            hgt = 0.5 + 0.45 * np.sin(lu * 13 + tt * 6) * min(1, en)
            bars = ((1 - lv) < hgt).astype(np.float32)[..., None] * (0.4 + 0.6 * pulse)
        elif mode == 2:  # radial pulse
            rr = np.hypot((lu - 0.5) * 2, (lv - 0.5) * 1.1)
            bars = ((np.sin(rr * 14 - tt * 8) > 0.6) * (0.5 + 0.5 * pulse))[..., None]
        lowres = base * (0.12 + 0.25 * wave_[..., None]) + bars * cB * 0.7
        led = cv2.resize(lowres.astype(np.float32), (LED_W, LED_H), interpolation=cv2.INTER_NEAREST)
        led *= (0.35 + 0.65 * min(1, en))
    img[LED[1]:LED[3], LED[0]:LED[2]] = img[LED[1]:LED[3], LED[0]:LED[2]] * 0.3 + led * LED_GRID

    # floor wash + spot pool
    S = (0.25 + 0.95 * show) if tt > 0.6 else 0.05
    wash = (cA + cB) * 0.5
    img += FLOOR[..., None] * wash * (0.04 + 0.08 * pulse) * show
    img += POOL[..., None] * lin((255, 245, 225)) * 0.22 * S

    # character
    bounce = 0.0
    sway = 0.0
    if active:
        bounce = abs(math.sin(math.pi * (tt - MUSIC_START) / BEAT)) * (4 + 14 * min(1, en))
        sway = math.sin(math.pi * (tt - MUSIC_START) / BEAT / 2) * (1.5 + 3 * min(1, en))
    elif tt > MUSIC_END:
        j = tt - MUSIC_END
        bounce = max(0, math.sin(min(j, 0.6) / 0.6 * math.pi)) * 55
    swing = 0.0
    if active and (bi // 4) % 4 == 0 and bi % 4 < 2 and bi >= 16:
        u = (bi % 4 + ph) / 2
        swing = math.sin(math.pi * u) ** 1.5 * (62 if en > 0.85 else 45)
    elif tt > MUSIC_END - 2 * BEAT and tt < MUSIC_END + 1.2:
        u = min(1, (tt - (MUSIC_END - 2 * BEAT)) / (2 * BEAT + 1.2))
        swing = math.sin(math.pi * u) * 66
    sway -= swing * 0.06
    body_l = CH_RGBA.copy()
    if swing > 0.5:
        st_rgba = np.zeros((PH, PW, 4), np.float32)
        moving = 0.1 < u < 0.9
        for k_, w_ in ((0, 0.6), (5, 0.25), (10, 0.15)):
            st_rgba += rod_layer(max(0, swing - (k_ if moving else 0))) * w_
    else:
        st_rgba = ROD_REST
    sa = st_rgba[..., 3:4]
    body_l[..., :3] = body_l[..., :3] * (1 - sa) + st_rgba[..., :3]
    body_l[..., 3:4] = body_l[..., 3:4] + sa * (1 - body_l[..., 3:4])
    ha = HANDS_L[..., 3:4]
    body_l[..., :3] = body_l[..., :3] * (1 - ha) + HANDS_L[..., :3]
    body_l[..., 3:4] = body_l[..., 3:4] + ha * (1 - body_l[..., 3:4])
    Mx = cv2.getRotationMatrix2D(FEET_PAD, sway, 1.0)
    rgba = cv2.warpAffine(body_l, Mx, (PW, PH), flags=cv2.INTER_LINEAR)
    rim = cv2.warpAffine(CH_RIM, Mx, (PW, PH), flags=cv2.INTER_LINEAR)
    al = rgba[..., 3:4]
    warm = lin((255, 246, 232))
    lit = rgba[..., :3] * (0.15 + 0.62 * S * warm + 0.25 * wash * pulse * show)
    lit += rim[..., 0:1] * cA * 1.2 * show + rim[..., 1:2] * cB * 1.2 * show + rim[..., 2:3] * warm * 0.6 * show
    x0 = int(960 - FEET_PAD[0])
    y0 = int(FEET_Y - bounce - FEET_PAD[1])
    reg = img[y0:y0 + PH, x0:x0 + PW]
    # reflection (mirror about the floor line)
    refl_h = 150
    rows = np.arange(FEET_Y, FEET_Y + refl_h)
    srow = 2 * FEET_Y - rows - y0
    ok = (srow >= 0) & (srow < PH)
    if ok.any():
        fade = (0.22 * (1 - (rows - FEET_Y) / refl_h))[:, None, None]
        rl = lit[srow[ok]] * al[srow[ok]] * fade[ok]
        ra = al[srow[ok]] * fade[ok]
        rl = cv2.blur(rl, (5, 9)); ra = cv2.blur(ra, (5, 9))[..., None] if ra.ndim == 3 and ra.shape[2] == 1 else cv2.blur(ra, (5, 9))
        if ra.ndim == 2:
            ra = ra[..., None]
        tgt = img[rows[ok], x0:x0 + PW]
        img[rows[ok], x0:x0 + PW] = tgt * (1 - ra) + rl
    reg[:] = reg * (1 - al) + lit * al
    head_y = y0 + M + 60

    # side screens (IMAG: live feed of the singer)
    crop = img[int(head_y - 40):int(head_y - 40 + 360), 640:1280]
    feed = cv2.resize(crop, (SCR[0][2] - SCR[0][0], SCR[0][3] - SCR[0][1]), interpolation=cv2.INTER_AREA)
    feed = feed * 1.25 * show + 0.01
    for s in SCR:
        img[s[1]:s[3], s[0]:s[2]] = feed

    # beams + follow spots in haze (quarter res)
    beams = np.zeros((QH, QW, 3), np.float32)
    if show > 0:
        hzx = int((tt * 9) % QW); hzy = int((math.sin(tt * 0.13) * 0.5 + 0.5) * QH * 0.8)
        haze = HAZE[hzy:hzy + QH, hzx:hzx + QW]
        mode = grp % 4
        inten = (0.25 + 0.55 * hype + 0.4 * pulse) * show
        for i, (hx, hy) in enumerate(HEADS):
            if mode == 0:
                ang = math.sin(tt * 1.1 + i * 0.7) * 0.6
            elif mode == 1:
                ang = (i - 3.5) * 0.12 * (1 + 0.6 * math.sin(tt * 0.9))
            elif mode == 2:
                ang = (0.45 if i % 2 else -0.45) * math.sin(tt * 1.4)
            else:
                ang = math.sin(tt * 2.2 + i * 1.3) * 0.35 + (i - 3.5) * 0.05
            if not active:
                ang = (i - 3.5) * 0.08 + 0.1 * math.sin(tt * 0.6 + i)
            L = 300
            sp = 0.045
            p0 = (hx / 4, hy / 4)
            pts = np.array([[p0[0] - 1.5, p0[1]], [p0[0] + 1.5, p0[1]],
                            [p0[0] + math.sin(ang + sp) * L, p0[1] + math.cos(ang + sp) * L],
                            [p0[0] + math.sin(ang - sp) * L, p0[1] + math.cos(ang - sp) * L]], np.int32)
            m = np.zeros((QH, QW), np.float32)
            cv2.fillConvexPoly(m, pts, 1.0, cv2.LINE_AA)
            col = cA if i % 2 == 0 else cB
            beams += (m * FALL[i])[..., None] * col * inten
        for j, (sx, sy) in enumerate(FS_SRC):
            m = np.zeros((QH, QW), np.float32)
            tx, ty = 960 / 4, (FEET_Y - 300) / 4
            dx, dy = tx - sx / 4, ty - sy / 4
            nrm = math.hypot(dx, dy); nx, ny = -dy / nrm, dx / nrm
            w0, w1 = 4, 55
            ex, ey = sx / 4 + dx * 1.5, sy / 4 + dy * 1.5
            pts = np.array([[sx / 4 + nx * w0, sy / 4 + ny * w0], [sx / 4 - nx * w0, sy / 4 - ny * w0],
                            [ex - nx * w1 * 1.5, ey - ny * w1 * 1.5], [ex + nx * w1 * 1.5, ey + ny * w1 * 1.5]], np.int32)
            cv2.fillConvexPoly(m, pts, 1.0, cv2.LINE_AA)
            beams += (m * FALL_FS[j])[..., None] * warm * 0.10 * S
        beams *= (0.25 + 1.3 * haze[..., None])
        beams = cv2.GaussianBlur(beams, (0, 0), 1.5)
        img += cv2.resize(beams, (WW, WH), interpolation=cv2.INTER_LINEAR)
        img += cv2.resize(haze, (WW, WH))[..., None] * wash * 0.035 * show
        for i, (hx, hy) in enumerate(HEADS):
            col = cA if i % 2 == 0 else cB
            y1, x1 = hy - 32, hx - 32
            img[y1:y1 + 65, x1:x1 + 65] += FLARE * (0.3 + 0.7 * col) * inten * 0.8
    # stage-lip LEDs
    for k_, x in enumerate(LIP_X):
        c = (cA if (k_ + (bi if active else 0)) % 2 else cB) * (0.3 + 0.7 * pulse) * show
        cv2.circle(img, (int(x), 914), 3, c.tolist(), -1)

    # confetti in choruses / finale
    ca = min(1, max(0, (en - 0.92) / 0.08)) if active else (1.0 if tt > MUSIC_END else 0.0)
    if ca > 0:
        n = int(NC * ca)
        ys = (CF['y'][:n] + CF['vy'][:n] * tt) % 1300 - 100
        xs = CF['x'][:n] + CF['vx'][:n] * tt % WW + np.sin(tt * 2 + CF['ph'][:n]) * 25
        xs %= WW
        for i in range(n):
            r_ = CF['ph'][i] + tt * CF['sp'][i]
            w = 9 * abs(math.cos(r_)) + 1
            hgt = 6
            br = 0.4 + 0.9 * abs(math.sin(r_ * 1.3))
            pts = np.array([[xs[i] - w, ys[i] - hgt], [xs[i] + w, ys[i] - hgt * 0.6],
                            [xs[i] + w, ys[i] + hgt], [xs[i] - w, ys[i] + hgt * 0.6]], np.int32)
            cv2.fillConvexPoly(img, pts, (CF['col'][i] * br).tolist(), cv2.LINE_AA)

    # crowd (half res, defocused)
    HW, HH = WW // 2, WH // 2
    cm = np.zeros((HH, HW), np.float32)
    gl = np.zeros((HH, HW, 3), np.float32)
    beatpos = (tt - MUSIC_START) / BEAT if active else tt * 0.4
    for p in CROWD:
        r = p['r'] / 2
        jump = abs(math.sin(math.pi * beatpos + p['ph'] * 0.25)) * r * 0.35 * (min(1, en) if active else 0.2)
        x, y = p['x'] / 2, p['y'] / 2 - jump
        up = p['up'] < (0.25 + 0.6 * min(1, en)) if active else p['up'] < 0.15
        cv2.ellipse(cm, (int(x), int(y + r * 1.9)), (int(r * 1.55), int(r * 1.3)), 0, 0, 360, 1.0, -1)
        cv2.circle(cm, (int(x), int(y)), int(r), 1.0, -1)
        if up:
            sw = math.sin(math.pi * beatpos + p['ph']) * 0.5
            for side in ((1, -1) if p['two'] else (1,)):
                sx_, sy_ = x + side * r * 0.9, y + r * 1.0
                hx_, hy_ = sx_ + side * r * 0.3 + math.sin(sw) * r * 0.8, y - r * 1.6
                cv2.line(cm, (int(sx_), int(sy_)), (int(hx_), int(hy_)), 1.0, max(2, int(r * 0.45)))
                if p['stick'] and side == 1:
                    ex, ey = hx_ + math.sin(sw) * r * 1.4, hy_ - math.cos(sw) * r * 1.4
                    cv2.line(gl, (int(hx_), int(hy_)), (int(ex), int(ey)), p['col'].tolist(), max(2, int(r * 0.22)))
    cm = cv2.GaussianBlur(cm, (0, 0), 2.2)
    rimc = np.clip(cm - np.roll(cm, 4, axis=0), 0, 1)
    glb = cv2.GaussianBlur(gl, (0, 0), 5) * 2.2 + gl * 0.9
    cm_f = cv2.resize(cm, (WW, WH))[..., None]
    sil = lin((4, 3, 7))
    img = img * (1 - cm_f) + cm_f * sil
    img += cv2.resize(rimc, (WW, WH))[..., None] * (wash * 0.6 + 0.15) * show
    img += cv2.resize(glb, (WW, WH)) * show

    # strobe on downbeats of loud parts, finale flash
    fl = 0.0
    if active and bi % 4 == 0 and en > 0.95:
        fl = 0.28 * math.exp(-ph * 9)
    if MUSIC_END <= tt < MUSIC_END + 0.5:
        fl = 0.8 * (1 - (tt - MUSIC_END) / 0.5)
    if fl:
        img += fl

    # camera
    cx, cy, cw_, shot = camera(tt, bi, head_y)
    ch_ = cw_ * 9 / 16
    cx = min(max(cx, cw_ / 2), WW - cw_ / 2)
    cy = min(max(cy, ch_ / 2), WH - ch_ / 2)
    s = OW / cw_
    A = np.array([[s, 0, OW / 2 - cx * s], [0, s, OH / 2 - cy * s]], np.float32)
    out = cv2.warpAffine(img, A, (OW, OH), flags=cv2.INTER_LINEAR)

    # post: bloom, tonemap, grade, vignette, grain
    small = cv2.resize(out, (OW // 4, OH // 4), interpolation=cv2.INTER_AREA)
    br = np.clip(small - 0.75, 0, None)
    bloom = cv2.GaussianBlur(br, (0, 0), 6) + cv2.GaussianBlur(br, (0, 0), 18)
    out += cv2.resize(bloom, (OW, OH)) * 0.6
    out = 1 - np.exp(-out * 1.35)
    out = out * VIGN
    lum = out.mean(2, keepdims=True)
    out = out + (lin((10, 0, 20)) - 0) * (1 - lum) * 0.15  # lift shadows to purple
    out += GRAIN[f % len(GRAIN)]

    # broadcast overlays
    k = min(1, max(0, (tt - (INTRO + 4)) / 0.5)) * min(1, max(0, (INTRO + 14 - tt) / 0.5))
    if k > 0:
        a_ = TITLE_OV[..., 3:4] * k
        out = out * (1 - a_) + TITLE_OV[..., :3] * a_
    if 1 < tt < DUR - 1.5:
        blink = 1.0 if (tt % 1.2) < 0.8 else 0.35
        reg = out[24:74, 28:188]
        a_ = LIVE_OV[..., 3:4] * 0.9
        a_ = a_ * np.array([1], np.float32)
        col = LIVE_OV[..., :3].copy()
        col[:, :30] *= blink
        out[24:74, 28:188] = reg * (1 - a_) + col * a_

    fade = min(1, tt / 1.0, (DUR - tt) / 1.2)
    out *= max(0, fade)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def render_chunk(args):
    idx, a0, a1 = args
    path = WORK + f'part{idx}.mp4'
    ff = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24',
                           '-s', f'{OW}x{OH}', '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                           '-crf', '18', '-preset', 'medium', path], stdin=subprocess.PIPE)
    for f in range(a0, a1):
        fr = render(f)
        ff.stdin.write(fr[..., ::-1].tobytes())
        if (f - a0) % 300 == 0:
            print(f'chunk{idx}: {f - a0}/{a1 - a0}', flush=True)
    ff.stdin.close(); ff.wait()
    return path


if __name__ == '__main__':
    if PREVIEW:
        for s in PREVIEW.split(','):
            fr = render(int(float(s) * FPS))
            Image.fromarray(fr).save(WORK + f'prev_{s}.png')
        print('preview done')
        sys.exit()
    NP = 4
    bounds = np.linspace(0, NF, NP + 1).astype(int)
    with Pool(NP) as pool:
        parts = pool.map(render_chunk, [(i, bounds[i], bounds[i + 1]) for i in range(NP)])
    with open(WORK + 'list.txt', 'w') as fh:
        for p in parts:
            fh.write(f"file '{p}'\n")
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', WORK + 'list.txt',
                    '-i', WORK + 'audio.wav', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest',
                    '-movflags', '+faststart', OUT], check=True)
    print('done', OUT)
