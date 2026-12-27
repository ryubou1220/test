"""台本(script.md)から解説動画を組み立てる。

使い方:
  python3 build.py              # 本番（edge-tts で音声を作って全編を書き出す）
  python3 build.py --preview 2  # 音声なし・先頭2章だけで見た目を確認する

キャラクター画像は assets/ryubou_<ポーズ>.png（背景透過PNG）。ポーズは POSES を参照。
音声ファイルを自分で用意する場合は audio/0001.mp3 … の名前で置けば TTS を飛ばす。
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 1920, 1080
FONT_REG = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
VOICE = "ja-JP-KeitaNeural"
RATE = "+5%"
GAP = 0.35          # 字幕と字幕の間の無音（秒）
CHAPTER_GAP = 0.8   # 章の切り替わりの無音（秒）

BG_TOP = (14, 22, 48)
BG_BOTTOM = (28, 42, 78)
CARD = (30, 46, 86)
CARD_LINE = (70, 98, 150)
WHITE = (245, 247, 252)
MUTED = (178, 192, 220)
ACCENT = (246, 166, 35)

# 章ごとのりゅう坊のポーズ（assets/ryubou_<名前>.png）。台本の「> ポーズ: run」で場面ごとに上書きできる。
POSES = {
    "オープニング": "point",
    "この動画でわかること": "point",
    "才能ではなく順番の問題": "crossed",
    "間違ったスタート地点": "point",
    "60点の商品から始める": "point",
    "完璧主義は出した後に使う": "crossed",
    "ズレた努力の正体": "crossed",
    "正しい努力の5ステップ": "run",
    "最初の一歩は紙1枚": "run",
    "続けられる人の思考": "crossed",
    "実践ロードマップ": "run",
    "今週の一歩": "jump",
    "まとめ": "crossed",
    "本の紹介": "jump",
}


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size, index=0)


# ---------- 台本の読み込み ----------
def parse(path):
    text = path.read_text(encoding="utf-8").split("\n---\n", 1)[1]
    chapters = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        lines = block.split("\n")
        ch = {"title": lines[0].strip(), "items": []}
        slide = None
        pose = POSES.get(ch["title"], "point")
        for ln in lines[1:]:
            ln = ln.strip()
            if not ln:
                continue
            if ln.startswith("> ポーズ:"):
                pose = ln.split(":", 1)[1].strip()
                continue
            if ln.startswith("> スライド:"):
                parts = [p.strip() for p in ln.split(":", 1)[1].split("|")]
                slide = {"head": parts[0], "bullets": parts[1:]}
            else:
                for chunk in split_subtitles(ln):
                    ch["items"].append({"slide": slide, "text": chunk, "pose": pose})
        chapters.append(ch)
    return chapters


def split_subtitles(par, limit=52):
    """段落を、字幕2行(1行26字程度)に収まる単位に区切る。"""
    sents = [s for s in re.split(r"(?<=[。？！])", par) if s]
    out, cur = [], ""
    for s in sents:
        if cur and len(cur) + len(s) > limit:
            out.append(cur)
            cur = s
        else:
            cur += s
    if cur:
        out.append(cur)
    return out


# ---------- 絵づくり ----------
def _greedy(draw, text, fnt, max_w):
    lines, cur = [], ""
    for c in text:
        if draw.textlength(cur + c, font=fnt) > max_w and cur:
            if c in "、。」』）！？ー":      # 句読点・閉じ括弧は行頭に置かない
                cur += c
                continue
            nxt = c
            while cur and cur[-1] in "「『（":  # 開き括弧は行末に置かない
                nxt = cur[-1] + nxt
                cur = cur[:-1]
            lines.append(cur)
            cur = nxt
        else:
            cur += c
    if cur:
        lines.append(cur)
    return lines


def wrap(draw, text, fnt, max_w):
    """行数は最小のまま、各行の長さをそろえて折り返す（1〜2文字だけの行を作らない）。"""
    lines = _greedy(draw, text, fnt, max_w)
    if len(lines) < 2:
        return lines
    total = draw.textlength(text, font=fnt)
    w = total / len(lines)
    while w < max_w:
        trial = _greedy(draw, text, fnt, w)
        if len(trial) == len(lines):
            return trial
        w += 12
    return lines


_CHARS = {}


def character(pose):
    if pose not in _CHARS:
        p = ROOT / "assets" / f"ryubou_{pose}.png"
        im = Image.open(p).convert("RGBA")
        im.thumbnail((620, 900), Image.LANCZOS)
        _CHARS[pose] = im
    return _CHARS[pose]


_BG = None


def background():
    """紺のグラデーションに、ぼんやり夜景のビル並み。"""
    global _BG
    if _BG is None:
        import random
        rnd = random.Random(7)
        im = Image.new("RGBA", (W, H))
        d = ImageDraw.Draw(im)
        for y in range(H):
            k = y / H
            d.line((0, y, W, y), fill=tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * k) for i in range(3)))
        city = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cd = ImageDraw.Draw(city)
        x = 0
        while x < W:
            bw = rnd.randint(70, 160)
            top = rnd.randint(560, 860)
            cd.rectangle((x, top, x + bw, H), fill=(10, 16, 36, 150))
            for wy in range(top + 18, H - 10, 30):
                for wx in range(x + 12, x + bw - 12, 24):
                    if rnd.random() < 0.28:
                        cd.rectangle((wx, wy, wx + 9, wy + 13), fill=(255, 210, 120, 70))
            x += bw + rnd.randint(4, 20)
        im.alpha_composite(city)
        _BG = im
    return _BG.copy()


def outlined(d, xy, text, fnt, fill=WHITE, stroke=(8, 12, 28), width=5):
    d.text(xy, text, font=fnt, fill=fill, stroke_width=width, stroke_fill=stroke)


def render_frame(chapter_title, slide, subtitle, pose, out):
    im = background()
    d = ImageDraw.Draw(im)

    # 左上：章ラベル（オレンジ）
    lab = font(34, True)
    tw = d.textlength(chapter_title, font=lab)
    d.rounded_rectangle((80, 52, 80 + tw + 48, 110), radius=12, fill=ACCENT)
    d.text((104, 81), chapter_title, font=lab, fill=(20, 24, 40), anchor="lm")

    # 見出しとカード（右側はりゅう坊のために空ける）
    x0, y = 90, 150
    content_w = 1280
    if slide:
        hf = font(66, True)
        for ln in wrap(d, slide["head"], hf, content_w):
            d.text((x0, y), ln, font=hf, fill=WHITE)
            y += 90
        y += 26
        bf = font(44)
        for b in slide["bullets"]:
            lines = wrap(d, b, bf, content_w - 90)
            h = 34 + 60 * len(lines)
            d.rounded_rectangle((x0, y, x0 + content_w, y + h), radius=18, fill=CARD, outline=CARD_LINE, width=2)
            d.rectangle((x0, y + 14, x0 + 8, y + h - 14), fill=ACCENT)
            ty = y + 16
            for ln in lines:
                d.text((x0 + 44, ty), ln, font=bf, fill=WHITE)
                ty += 60
            y += h + 18

    # りゅう坊（右下、足元を少し画面外へ）
    c = character(pose)
    im.alpha_composite(c, (W - c.width - 70 + max(0, (c.width - 520) // 3), H - c.height + 40))

    # 字幕（下部・白文字に縁取り）
    sf = font(52, True)
    lines = wrap(d, subtitle, sf, 1340)[:3]
    ty = H - 40 - 72 * len(lines)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle((0, ty - 26, 1420, H), fill=(6, 10, 24, 150))
    im.alpha_composite(shade)
    d = ImageDraw.Draw(im)
    for ln in lines:
        outlined(d, (90, ty), ln, sf)
        ty += 72
    im.convert("RGB").save(out, quality=92)


# ---------- 音声 ----------
async def tts(text, out):
    import edge_tts
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    await edge_tts.Communicate(text, VOICE, rate=RATE, proxy=proxy).save(str(out))


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def silence(sec, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "anullsrc=r=24000:cl=mono", "-t", f"{sec:.3f}", "-q:a", "4", str(out)], check=True)


def fmt(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", type=int, default=0, help="音声なしで先頭N章だけ書き出す")
    args = ap.parse_args()

    chapters = parse(ROOT / "script.md")
    if args.preview:
        chapters = chapters[: args.preview]
    work = ROOT / "build"
    (work / "frames").mkdir(parents=True, exist_ok=True)
    audio_dir = ROOT / "audio"
    audio_dir.mkdir(exist_ok=True)

    concat_img, concat_aud, marks, srt = [], [], [], []
    t, n = 0.0, 0
    gap = work / "gap.mp3"
    silence(GAP, gap)
    cgap = work / "cgap.mp3"
    silence(CHAPTER_GAP, cgap)

    for ci, ch in enumerate(chapters):
        marks.append((t, ch["title"]))
        for it in ch["items"]:
            n += 1
            frame = work / "frames" / f"{n:04d}.jpg"
            render_frame(ch["title"], it["slide"], it["text"], it["pose"], frame)
            if args.preview:
                a = work / f"pv{n:04d}.mp3"
                silence(max(1.5, len(it["text"]) / 5.5), a)
            else:
                a = audio_dir / f"{n:04d}.mp3"
                if not a.exists():
                    asyncio.run(tts(it["text"], a))
            d = duration(a) + GAP
            srt.append((t, t + d - GAP, it["text"]))
            concat_aud += [a, gap]
            concat_img.append((frame, d))
            t += d
            print(f"\r{n} {fmt(t)}", end="", flush=True)
        # 章の切り替わり：最後の絵を少し延ばす
        concat_aud.append(cgap)
        f, d = concat_img[-1]
        concat_img[-1] = (f, d + CHAPTER_GAP)
        t += CHAPTER_GAP
    print()

    with open(work / "images.txt", "w") as fp:
        for f, d in concat_img:
            fp.write(f"file '{f}'\nduration {d:.3f}\n")
        fp.write(f"file '{concat_img[-1][0]}'\n")
    with open(work / "audio.txt", "w") as fp:
        for a in concat_aud:
            fp.write(f"file '{a}'\n")

    out = ROOT / ("preview.mp4" if args.preview else "ryubou_contents.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(work / "audio.txt"),
                    "-c:a", "libmp3lame", "-q:a", "2", str(work / "audio.mp3")], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(work / "images.txt"),
                    "-i", str(work / "audio.mp3"),
                    "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-tune", "stillimage",
                    "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)],
                   check=True)

    # YouTube用の目次と字幕ファイル
    (ROOT / "chapters.txt").write_text("\n".join(f"{fmt(s)} {title}" for s, title in marks) + "\n", encoding="utf-8")

    def ts(x):
        return f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{int(x * 1000 % 1000):03d}"
    (ROOT / "subtitles.srt").write_text(
        "".join(f"{i}\n{ts(a)} --> {ts(b)}\n{txt}\n\n" for i, (a, b, txt) in enumerate(srt, 1)), encoding="utf-8")
    print(json.dumps({"video": str(out), "length": fmt(t), "subtitles": len(srt)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
