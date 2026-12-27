"""YouTubeサムネイル（1280x720）を作る。参考動画と同じく夜景背景＋大きな見出し＋りゅう坊。"""
from pathlib import Path

from PIL import Image, ImageDraw

import build

ROOT = Path(__file__).resolve().parent
W, H = 1920, 1080


def main():
    im = build.background()
    d = ImageDraw.Draw(im)

    def big(xy, text, size, fill, stroke=(255, 255, 255), sw=10):
        d.text(xy, text, font=build.font(size, True), fill=fill, stroke_width=sw, stroke_fill=stroke)

    big((70, 50), "コンテンツ販売", 120, build.ACCENT, stroke=(10, 14, 30), sw=8)
    d.text((80, 215), "売れない人は「才能」ではなく", font=build.font(64, True), fill=build.WHITE)
    big((60, 330), "順番", 330, build.WHITE, stroke=(10, 14, 30), sw=12)
    big((60, 700), "を間違えている", 150, (230, 40, 40))

    tag = "60点で出す"
    tf = build.font(54, True)
    tw = d.textlength(tag, font=tf)
    d.rounded_rectangle((760, 470, 760 + tw + 60, 560), radius=14, fill=(10, 16, 40), outline=(90, 200, 255), width=4)
    d.text((790, 515), tag, font=tf, fill=(120, 220, 255), anchor="lm")

    c = Image.open(ROOT / "assets" / "ryubou_point.png").convert("RGBA")
    c.thumbnail((760, 1000), Image.LANCZOS)
    im.alpha_composite(c, (W - c.width - 30, H - c.height + 20))
    d = ImageDraw.Draw(im)
    d.text((W - 430, H - 120), "コンテンツクリエイター", font=build.font(36), fill=build.WHITE,
           stroke_width=4, stroke_fill=(10, 14, 30))
    d.text((W - 330, H - 75), "りゅう坊", font=build.font(48, True), fill=build.WHITE,
           stroke_width=5, stroke_fill=(10, 14, 30))
    im.convert("RGB").resize((1280, 720), Image.LANCZOS).save(ROOT / "thumbnail.jpg", quality=92)


if __name__ == "__main__":
    main()
