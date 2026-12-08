#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
吉卜力合集批量转码
------------------------------------------------------------------
· 720p H.264 (NVENC 硬件加速)，AAC 音频，faststart
· 按片长动态算码率，保证输出 < 1.85GB（GitHub Releases 上限 2GB）
· 输出到 _transcoded/<slug>.mp4，同时生成清单 _transcoded/manifest.json
· 支持断点续传：已转码的跳过

用法：python transcode.py
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

FFMPEG = r"D:/develop/Python/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe"
FFPROBE = None  # imageio-ffmpeg 不带 ffprobe，时长用 ffmpeg -i 解析

SRC_ROOT = Path(r"H:/吉卜力作品合集.Studio.Ghibli.Collection.1979-2016/吉卜力作品合集.Studio.Ghibli.Collection.1979-2016")
OUT_DIR = Path(__file__).parent / "_transcoded"
OUT_DIR.mkdir(exist_ok=True)

MAX_BYTES = int(1.85 * 1024**3)   # 目标上限 1.85GB
MAX_BITRATE_KBPS = 2600           # 码率上限（避免小片被拉太高）

# 已有中文名映射（目录名关键字 → (slug, 中文名, 英文名, 年份, 类型)）
META = {
    "Laputa":                ("laputa-castle-in-the-sky-1986",        "天空之城", "Laputa: Castle in the Sky", 1986),
    "Only.Yesterday":        ("only-yesterday-1991",                  "兒時的點點滴滴", "Only Yesterday", 1991),
    "Nausicaa":              ("nausicaa-1984",                       "風之谷", "Nausicaä of the Valley of the Wind", 1984),
    "Hisaishi":              ("hisaishi-in-budoukan-2008",            "久石讓 in 武道館", "Hisaishi Joe in Budoukan", 2008),
    "Whisper":               ("whisper-of-the-heart-1995",            "心之谷", "Whisper of the Heart", 1995),
    "Kiki":                  ("kikis-delivery-service-1989",          "魔女宅急便", "Kiki's Delivery Service", 1989),
    "Mononoke":              ("princess-mononoke-1997",               "魔法公主", "Princess Mononoke", 1997),
    "Racoon":                ("the-racoon-war-1994",                  "平成狸合戰", "The Racoon War", 1994),
    "Spirited.Away":         ("spirited-away-2001",                   "神隱少女", "Spirited Away", 2001),
    "Howl":                  ("howls-moving-castle-2004",             "霍爾的移動城堡", "Howl's Moving Castle", 2004),
    "Porco":                 ("porco-rosso-1992",                     "紅豬", "Porco Rosso", 1992),
    "Totoro":                ("my-neighbor-totoro-1988",              "龍貓", "My Neighbor Totoro", 1988),
    "Kingdom.of.Dreams":     ("the-kingdom-of-dreams-and-madness-2013", "夢與瘋狂的王國", "The Kingdom of Dreams and Madness", 2013),
    "Ponyo":                 ("ponyo-on-the-cliff-2008",              "崖上的波妞", "Ponyo on the Cliff", 2008),
    "Fireflies":             ("grave-of-the-fireflies-1988",          "螢火蟲之墓", "Grave of the Fireflies", 1988),
    "Red.Turtle":            ("the-red-turtle-2016",                  "紅烏龜", "The Red Turtle", 2016),
    "Ocean.Waves":           ("ocean-waves-1993",                     "海潮之聲", "Ocean Waves", 1993),
    "Kaguya":                ("the-tale-of-princess-kaguya-2013",     "輝耀姬物語", "The Tale of Princess Kaguya", 2013),
    "Wind.Rises":            ("the-wind-rises-2013",                  "風起", "The Wind Rises", 2013),
    "Earthsea":              ("tales-from-earthsea-2006",             "地海戰記", "Tales from Earthsea", 2006),
    "Lupin":                 ("lupin-the-castle-of-cagliostro-1979",  "魯邦三世卡里奧斯特羅之城", "Lupin III: The Castle of Cagliostro", 1979),
    "Yamadas":               ("my-neighbors-the-yamadas-1999",        "隔壁的山田君", "My Neighbors the Yamadas", 1999),
    "Cat.Returns":           ("the-cat-returns-2002",                 "貓的報恩", "The Cat Returns", 2002),
    "Poppy.Hill":            ("from-up-on-poppy-hill-2011",           "來自紅花坂", "From Up on Poppy Hill", 2011),
    "Arrietty":              ("the-borrower-arrietty-2010",           "借物少女艾莉緹", "The Borrower Arrietty", 2010),
    "Marnie":                ("when-marnie-was-there-2014",           "回憶中的瑪妮", "When Marnie Was There", 2014),
    "On.Your.Mark":          ("on-your-mark-1995",                    "On Your Mark", "On Your Mark", 1995),
    "Ghiblies":              ("ghiblies-episode-2-2002",              "吉卜力工作室特別短片合輯2", "Ghiblies Episode 2", 2002),
}


def get_duration(path):
    """用 ffmpeg -i 解析时长（秒）"""
    out = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True, errors="ignore").stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", out)
    if not m:
        return 0
    h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return h * 3600 + mi * 60 + s


def pick_meta(dirname):
    for key, meta in META.items():
        if key in dirname:
            return meta
    return None


def find_mkv(folder):
    for f in folder.iterdir():
        if f.suffix.lower() in (".mkv", ".mp4"):
            return f
    return None


def main():
    manifest = []
    mf_path = OUT_DIR / "manifest.json"
    if mf_path.exists():
        manifest = json.loads(mf_path.read_text(encoding="utf-8"))
    done_slugs = {m["slug"] for m in manifest}

    folders = sorted([d for d in SRC_ROOT.iterdir() if d.is_dir()])
    jobs = []
    for d in folders:
        meta = pick_meta(d.name)
        mkv = find_mkv(d)
        if not meta or not mkv:
            continue
        slug, cn, en, year = meta
        jobs.append((d, mkv, slug, cn, en, year))

    print(f"共 {len(jobs)} 部，已完成 {len(done_slugs)} 部")
    t_all = time.time()

    for idx, (d, mkv, slug, cn, en, year) in enumerate(jobs, 1):
        out = OUT_DIR / f"{slug}.mp4"
        if slug in done_slugs and out.exists():
            print(f"[{idx}/{len(jobs)}] 跳过（已完成）{cn}")
            continue

        dur = get_duration(mkv)
        if dur <= 0:
            print(f"[{idx}/{len(jobs)}] [WARN] 无法读取时长，跳过 {cn}")
            continue

        # 码率：总预算 / 时长，扣掉音频，限制上限
        audio_kbps = 128
        total_kbps = MAX_BYTES * 8 / dur / 1000
        v_kbps = int(min(total_kbps - audio_kbps, MAX_BITRATE_KBPS))
        v_kbps = max(v_kbps, 600)

        print(f"[{idx}/{len(jobs)}] {cn}  时长 {dur//60}分  码率 {v_kbps}k  ...", flush=True)
        t0 = time.time()

        cmd = [
            FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(mkv),
            "-vf", "scale=-2:720",
            "-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
            "-b:v", f"{v_kbps}k", "-maxrate", f"{v_kbps}k", "-bufsize", f"{v_kbps*2}k",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ac", "2",
            "-movflags", "+faststart",
            str(out),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, errors="ignore")
        if r.returncode != 0:
            print(f"   [FAIL] 失败: {r.stderr[-300:]}")
            continue

        size = out.stat().st_size
        el = time.time() - t0
        print(f"   [OK] {size/1048576:.0f}MB  用时 {el/60:.1f}分")

        manifest = [m for m in manifest if m["slug"] != slug]
        manifest.append({
            "slug": slug, "title": cn, "titleEn": en, "year": year,
            "duration": dur, "size": size,
        })
        mf_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n全部完成，总用时 {(time.time()-t_all)/60:.1f} 分钟")
    print(f"清单：{mf_path}")


if __name__ == "__main__":
    main()
