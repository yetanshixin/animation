#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
吉卜力封面批处理：源文件夹 cover.jpg → assets/cover/<slug>.jpg (600x840) + <slug>-banner.jpg (1280x720)
"""
from pathlib import Path
from PIL import Image, ImageFilter

SRC = Path(r"H:/吉卜力作品合集.Studio.Ghibli.Collection.1979-2016/吉卜力作品合集.Studio.Ghibli.Collection.1979-2016")
DST = Path(__file__).parent / "assets" / "cover"
DST.mkdir(parents=True, exist_ok=True)

# 目录关键字 → slug（与 transcode.py 的 META 一致）
MAP = {
    "Laputa":            "laputa-castle-in-the-sky-1986",
    "Only.Yesterday":    "only-yesterday-1991",
    "Nausicaa":          "nausicaa-1984",
    "Hisaishi":          "hisaishi-in-budoukan-2008",
    "Whisper":           "whisper-of-the-heart-1995",
    "Kiki":              "kikis-delivery-service-1989",
    "Mononoke":          "princess-mononoke-1997",
    "Racoon":            "the-racoon-war-1994",
    "Spirited.Away":     "spirited-away-2001",
    "Howl":              "howls-moving-castle-2004",
    "Porco":             "porco-rosso-1992",
    "Totoro":            "my-neighbor-totoro-1988",
    "Kingdom.of.Dreams": "the-kingdom-of-dreams-and-madness-2013",
    "Ponyo":             "ponyo-on-the-cliff-2008",
    "Fireflies":         "grave-of-the-fireflies-1988",
    "Red.Turtle":        "the-red-turtle-2016",
    "Ocean.Waves":       "ocean-waves-1993",
    "Kaguya":            "the-tale-of-princess-kaguya-2013",
    "Wind.Rises":        "the-wind-rises-2013",
    "Earthsea":          "tales-from-earthsea-2006",
    "Lupin":             "lupin-the-castle-of-cagliostro-1979",
    "Yamadas":           "my-neighbors-the-yamadas-1999",
    "Cat.Returns":       "the-cat-returns-2002",
    "Poppy.Hill":        "from-up-on-poppy-hill-2011",
    "Arrietty":          "the-borrower-arrietty-2010",
    "Marnie":            "when-marnie-was-there-2014",
    "On.Your.Mark":      "on-your-mark-1995",
    "Ghiblies":          "ghiblies-episode-2-2002",
}

COVER_W, COVER_H = 600, 840
BAN_W, BAN_H = 1280, 720


def fit(img, w, h, blur_bg=False):
    """等比缩放后居中裁切填满 w×h"""
    if blur_bg:
        bg = img.copy().resize((w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
        fg = img.copy()
        fg.thumbnail((w, h), Image.LANCZOS)
        canvas = bg
        canvas.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
        return canvas
    ratio = max(w / img.width, h / img.height)
    nw, nh = int(img.width * ratio + 0.5), int(img.height * ratio + 0.5)
    r = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    top = (nh - h) // 3          # 略偏上，保留人物头部
    return r.crop((left, top, left + w, top + h))


def main():
    done = 0
    for d in sorted(SRC.iterdir()):
        if not d.is_dir():
            continue
        slug = None
        for key, s in MAP.items():
            if key in d.name:
                slug = s
                break
        if not slug:
            continue
        src = d / "cover.jpg"
        if not src.exists():
            print(f"[SKIP] no cover: {d.name}")
            continue
        im = Image.open(src).convert("RGB")
        fit(im, COVER_W, COVER_H).save(DST / f"{slug}.jpg", "JPEG", quality=88, optimize=True)
        fit(im, BAN_W, BAN_H, blur_bg=True).save(DST / f"{slug}-banner.jpg", "JPEG", quality=86, optimize=True)
        print(f"[OK] {slug}  src={im.size}")
        done += 1
    print(f"\n共处理 {done} 部")


if __name__ == "__main__":
    main()
