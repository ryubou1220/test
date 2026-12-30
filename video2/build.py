"""収録音声（recordings/01.m4a …）と台本(script.md)から動画を組み立てる。

使い方:
  python3 build.py                 # 録音がある番号だけで書き出す（途中まででもOK）
  python3 build.py --missing tts   # 録音がない番号は合成音声で仮に埋める（全体の流れ確認用）

録音は番号ごとに1ファイル（01〜35）。形式は m4a / wav / mp3 など何でもよい。
前後の無音（録音の約2秒の待ち）は自動で切り、音量もそろえる。
字幕は、話の「間」を手がかりに台本の1行ずつに時間を割り当てる。
"""
import argparse
import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
# 1本目の動画と同じ見た目（背景・フォント・キャラ）を使う
import importlib.util
_spec = importlib.util.spec_from_file_location("video1_build", ROOT.parent / "video" / "build.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

W, H = base.W, base.H
base.ROOT = ROOT  # キャラクター画像は video2/assets から読む
GAP = 0.45          # 番号と番号の間の無音（秒）
CHAPTER_GAP = 1.0   # 章の切り替わりの無音（秒）
AUDIO_EXT = (".m4a", ".wav", ".mp3", ".aac", ".mp4", ".mov", ".ogg", ".flac", ".webm", ".caf", ".aiff", ".aif")


# ---------- 台本 ----------
def parse(path):
    text = path.read_text(encoding="utf-8").split("\n---\n", 1)[1]
    chapters = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        lines = block.split("\n")
        ch = {"title": lines[0].strip(), "parts": []}
        for part in re.split(r"^### ", "\n".join(lines[1:]), flags=re.M)[1:]:
            pl = part.split("\n")
            num, title = pl[0].split(" ", 1)
            p = {"num": num, "title": title.strip(), "slide": None, "pose": "point", "lines": []}
            for ln in pl[1:]:
                ln = ln.strip()
                if not ln:
                    continue
                if ln.startswith("> スライド:"):
                    parts = [x.strip() for x in ln.split(":", 1)[1].split("|")]
                    p["slide"] = {"head": parts[0], "bullets": parts[1:]}
                elif ln.startswith("> ポーズ:"):
                    p["pose"] = ln.split(":", 1)[1].strip()
                else:
                    p["lines"].append(ln)
            ch["parts"].append(p)
        chapters.append(ch)
    return chapters


# ---------- 絵 ----------
def render_frame(chapter_title, num, slide, subtitle, pose, out):
    im = base.background()
    d = ImageDraw.Draw(im)

    label = f"{chapter_title}"
    lab = base.font(34, True)
    tw = d.textlength(label, font=lab)
    d.rounded_rectangle((80, 52, 80 + tw + 48, 110), radius=12, fill=base.ACCENT)
    d.text((104, 81), label, font=lab, fill=(20, 24, 40), anchor="lm")

    x0, top, bottom = 90, 150, 870
    content_w = 1280
    if slide:
        # 入りきるまで文字を小さくする
        for hs, bs in ((66, 44), (60, 40), (56, 36), (52, 33), (48, 30)):
            hf, bf = base.font(hs, True), base.font(bs)
            head = base.wrap(d, slide["head"], hf, content_w)
            items = [base.wrap(d, b, bf, content_w - 90) for b in slide["bullets"]]
            lh = int(bs * 1.38)
            total = len(head) * int(hs * 1.36) + 26 + sum(30 + lh * len(it) + 14 for it in items)
            if top + total <= bottom:
                break
        y = top
        for ln in head:
            d.text((x0, y), ln, font=hf, fill=base.WHITE)
            y += int(hs * 1.36)
        y += 26
        for lines in items:
            h = 30 + lh * len(lines)
            d.rounded_rectangle((x0, y, x0 + content_w, y + h), radius=16, fill=base.CARD, outline=base.CARD_LINE, width=2)
            d.rectangle((x0, y + 12, x0 + 8, y + h - 12), fill=base.ACCENT)
            ty = y + 14
            for ln in lines:
                d.text((x0 + 40, ty), ln, font=bf, fill=base.WHITE)
                ty += lh
            y += h + 14

    c = base.character(pose)
    im.alpha_composite(c, (W - c.width - 70 + max(0, (c.width - 520) // 3), H - c.height + 40))

    sf = base.font(52, True)
    lines = base.wrap(d, subtitle, sf, 1340)[:3]
    ty = H - 40 - 72 * len(lines)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle((0, ty - 26, 1420, H), fill=(6, 10, 24, 150))
    im.alpha_composite(shade)
    d = ImageDraw.Draw(im)
    for ln in lines:
        base.outlined(d, (90, ty), ln, sf)
        ty += 72
    im.convert("RGB").save(out, quality=92)


# ---------- 音声 ----------
def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], check=True)


def find_recording(rec_dir, num):
    for f in sorted(rec_dir.iterdir()):
        if f.suffix.lower() in AUDIO_EXT and re.match(rf"0*{int(num)}(\D|$)", f.stem):
            return f
    return None


def prepare(src, out):
    """前後の無音を切り、音量をそろえて 48kHz モノラル wav にする。"""
    trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.25:detection=peak,"
            "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.35:detection=peak,areverse,"
            "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=11")
    ff("-i", src, "-vn", "-af", trim, "-ar", 48000, "-ac", 1, out)


def tts_placeholder(text, out, work):
    import edge_tts
    mp3 = work / (out.stem + ".mp3")
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    asyncio.run(edge_tts.Communicate(text, base.VOICE, rate="+5%", proxy=proxy).save(str(mp3)))
    ff("-i", mp3, "-ar", 48000, "-ac", 1, out)


def silences(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "silencedetect=noise=-38dB:d=0.22",
                        "-f", "null", "-"], capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [(s + e) / 2 for s, e in zip(starts, ends)]


def line_times(lines, dur, pauses):
    """台本の行の区切りを、目安の位置（文字数の比）にいちばん近い「間」に合わせる。"""
    total = sum(len(l) for l in lines)
    cuts, acc, last = [], 0, 0.0
    for l in lines[:-1]:
        acc += len(l)
        target = dur * acc / total
        cand = [p for p in pauses if p > last + 0.6 and abs(p - target) < max(1.2, dur * 0.08)]
        t = min(cand, key=lambda p: abs(p - target)) if cand else max(target, last + 0.6)
        cuts.append(t)
        last = t
    edges = [0.0] + cuts + [dur]
    return [(edges[i], edges[i + 1]) for i in range(len(lines))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recordings", default=str(ROOT / "recordings"))
    ap.add_argument("--missing", choices=["skip", "tts"], default="skip",
                    help="録音がない番号を飛ばす(skip)か、合成音声で仮に埋める(tts)")
    ap.add_argument("--upto", type=int, default=99, help="この番号までで止める（途中までの動画用）")
    ap.add_argument("--out", default=str(ROOT / "ryubou_video2.mp4"))
    args = ap.parse_args()

    rec_dir = Path(args.recordings)
    chapters = parse(ROOT / "script.md")
    work = ROOT / "build"
    (work / "frames").mkdir(parents=True, exist_ok=True)
    (work / "audio").mkdir(exist_ok=True)
    gap, cgap = work / "gap.wav", work / "cgap.wav"
    ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", GAP, gap)
    ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", CHAPTER_GAP, cgap)

    imgs, auds, marks, srt, used, missing = [], [], [], [], [], []
    t, n = 0.0, 0
    for ch in chapters:
        chapter_started = False
        for p in ch["parts"]:
            if int(p["num"]) > args.upto:
                continue
            src = find_recording(rec_dir, p["num"]) if rec_dir.exists() else None
            wav = work / "audio" / f"{p['num']}.wav"
            if src:
                prepare(src, wav)
                used.append(p["num"])
            elif args.missing == "tts":
                tts_placeholder("".join(p["lines"]), wav, work / "audio")
                missing.append(p["num"])
            else:
                missing.append(p["num"])
                continue
            if not chapter_started:
                if imgs:  # 章の切り替わりに少し間を置く
                    auds[-1] = cgap
                    f, d = imgs[-1]
                    imgs[-1] = (f, d - GAP + CHAPTER_GAP)
                    t += CHAPTER_GAP - GAP
                marks.append((t, ch["title"]))
                chapter_started = True
            dur = base.duration(wav)
            for (a, b), line in zip(line_times(p["lines"], dur, silences(wav)), p["lines"]):
                n += 1
                frame = work / "frames" / f"{n:04d}.jpg"
                render_frame(ch["title"], p["num"], p["slide"], line, p["pose"], frame)
                imgs.append((frame, b - a))
                srt.append((t + a, t + b, line))
            auds += [wav, gap]
            f, d = imgs[-1]
            imgs[-1] = (f, d + GAP)
            t += dur + GAP
            print(f"{p['num']} {'録音' if src else '合成'} {base.fmt(t)}", flush=True)

    if not imgs:
        sys.exit(f"録音が見つかりません: {rec_dir} に 01.m4a のような名前で置いてください")

    with open(work / "images.txt", "w") as fp:
        for f, d in imgs:
            fp.write(f"file '{f}'\nduration {d:.3f}\n")
        fp.write(f"file '{imgs[-1][0]}'\n")
    with open(work / "audio.txt", "w") as fp:
        for a in auds:
            fp.write(f"file '{a}'\n")
    ff("-f", "concat", "-safe", 0, "-i", work / "audio.txt", "-c:a", "pcm_s16le", work / "audio_all.wav")
    ff("-f", "concat", "-safe", 0, "-i", work / "images.txt", "-i", work / "audio_all.wav",
       "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-tune", "stillimage", "-crf", 20,
       "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", args.out)

    (ROOT / "chapters.txt").write_text("\n".join(f"{base.fmt(s)} {title}" for s, title in marks) + "\n", encoding="utf-8")

    def ts(x):
        return f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{int(x * 1000 % 1000):03d}"
    (ROOT / "subtitles.srt").write_text(
        "".join(f"{i}\n{ts(a)} --> {ts(b)}\n{txt}\n\n" for i, (a, b, txt) in enumerate(srt, 1)), encoding="utf-8")
    print(f"完成: {args.out}  長さ {base.fmt(t)}  録音 {len(used)}本 / 未収録 {', '.join(missing) or 'なし'}")


if __name__ == "__main__":
    main()
