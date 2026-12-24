#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量导入 D:/download/字幕 下的吉卜力字幕 → assets/subs/ + index.json"""
import json
import os
import re
import subprocess
from pathlib import Path

FFMPEG = r"D:/develop/Python/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe"
SRC = Path("D:/download/字幕")
ROOT = Path(__file__).resolve().parents[2]
SUBS = ROOT / "assets" / "subs"
INDEX = SUBS / "index.json"

# 日文片名 → slug
MAP = {
    "おもひでぽろぽろ.1991": "only-yesterday-1991",
    "かぐや姫の物語 (2013)": "the-tale-of-princess-kaguya-2013",
    "となりのトトロ(1988)": "my-neighbor-totoro-1988",
    "もののけ姫(1997)": "princess-mononoke-1997",
    "ゲド戦記.2006": "tales-from-earthsea-2006",
    "コクリコ坂から (2011)": "from-up-on-poppy-hill-2011",
    "ハウルの動く城(2004)": "howls-moving-castle-2004",
    "ホーホケキョ となりの山田くん.1999": "my-neighbors-the-yamadas-1999",
    "ルパン三世 カリオストロの城 (1979)": "lupin-the-castle-of-cagliostro-1979",
    "借りぐらしのアリエッティ (2010)": "the-borrower-arrietty-2010",
    "千と千尋の神隠し.2001": "spirited-away-2001",
    "天空の城ラピュタ.1986": "laputa-castle-in-the-sky-1986",
    "崖の上のポニョ (2008)": "ponyo-on-the-cliff-2008",
    "平成狸合戦ぽんぽこ (1994)": "the-racoon-war-1994",
    "思い出のマーニー (2014)": "when-marnie-was-there-2014",
    "海がきこえる (1993)": "ocean-waves-1993",
    "火垂るの墓.1988": "grave-of-the-fireflies-1988",
    "猫の恩返し.2002": "the-cat-returns-2002",
    "紅の豚": "porco-rosso-1992",
    "耳をすませば.1995": "whisper-of-the-heart-1995",
    "風の谷のナウシカ(1984)": "nausicaa-1984",
    "風立ちぬ(2013)": "the-wind-rises-2013",
    "魔女の宅急便 (1989)": "kikis-delivery-service-1989",
}


def to_vtt(src: Path, dst: Path):
    r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(src), str(dst)],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode == 0, r.stderr[-200:]


def main():
    SUBS.mkdir(parents=True, exist_ok=True)
    idx = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}

    ok, fail, skip = 0, 0, 0
    for f in sorted(SRC.iterdir()):
        if f.suffix.lower() not in (".ass", ".srt", ".ssa", ".vtt"):
            continue
        slug = MAP.get(f.stem)
        if not slug:
            print(f"[跳过] 无映射: {f.name}")
            skip += 1
            continue
        dst = SUBS / f"{slug}.vtt"
        good, err = to_vtt(f, dst)
        if not good:
            print(f"[失败] {slug}: {err}")
            fail += 1
            continue
        n = dst.read_text(encoding="utf-8", errors="replace").count("-->")
        size = dst.stat().st_size
        idx[slug] = f"{slug}.vtt"
        print(f"[OK] {slug:45s} {n:5d} 条  {size/1024:5.0f}KB")
        ok += 1

    INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n成功 {ok}，失败 {fail}，跳过 {skip}")
    print(f"清单共 {len(idx)} 部：{INDEX}")


if __name__ == "__main__":
    main()
