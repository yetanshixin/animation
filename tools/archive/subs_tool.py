#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
字幕工具：ASS/SRT/SSA → WebVTT，并自动登记到 assets/subs/index.json

用法
----
  # 单个文件（会自动用文件名推断动漫 id）
  python subs_tool.py "D:/字幕/神隱少女.chs.ass" --id spirited-away-2001

  # 整个目录（按文件名匹配 id）
  python subs_tool.py "D:/字幕/吉卜力/" --match-by-name

  # TV 多集（指定集号）
  python subs_tool.py "D:/字幕/魔美第01话.ass" --id esper-mami --ep 1

选项
----
  --id ID        动漫 id（对应 data/animes/<id>.js）
  --ep N         集号（TV 番必填；剧场版不用）
  --lang LANG    字幕语言标签，默认 zh
  --label TEXT   播放器里显示的名称，默认「中文」
  --match-by-name  目录模式下，从文件名自动猜 id（匹配 assets/cover 里已有的图）
  --force        覆盖已存在的 vtt
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

FFMPEG = r"D:/develop/Python/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe"

ROOT = Path(__file__).resolve().parents[2]
SUBS_DIR = ROOT / "assets" / "subs"
COVER_DIR = ROOT / "assets" / "cover"
INDEX = SUBS_DIR / "index.json"
SUB_EXT = {".ass", ".srt", ".ssa", ".vtt", ".sub"}


def to_vtt(src: Path, dst: Path) -> bool:
    """用 ffmpeg 把字幕转成 WebVTT"""
    if src.suffix.lower() == ".vtt":
        dst.write_bytes(src.read_bytes())
        return True
    r = subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), str(dst)],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        print(f"  [失败] {src.name}: {r.stderr[-200:]}")
        return False
    return True


def load_index():
    if INDEX.exists():
        try:
            return json.loads(INDEX.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_index(m):
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def register(idx, anime_id, ep, filename):
    """登记到清单；ep 为 None 表示整部一个文件"""
    cur = idx.get(anime_id)
    if ep is None:
        if isinstance(cur, dict):
            cur["_single"] = filename
            idx[anime_id] = cur
        else:
            idx[anime_id] = filename
    else:
        if not isinstance(cur, dict):
            cur = {} if not cur else {"_single": cur}
        cur[str(ep)] = filename
        idx[anime_id] = cur


def guess_id_by_filename(name: str):
    """从字幕文件名猜动漫 id：匹配 assets/cover 下的图片名"""
    low = name.lower()
    for img in COVER_DIR.glob("*"):
        if img.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        aid = img.stem.replace("-banner", "")
        if aid.lower() in low:
            return aid
    return None


def process_one(src: Path, anime_id: str, ep, label, force):
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    if ep is None:
        out_name = f"{anime_id}.vtt"
    else:
        out_name = f"{anime_id}-ep{ep:03d}.vtt"
    dst = SUBS_DIR / out_name

    if dst.exists() and not force:
        print(f"  [跳过] 已存在 {out_name}")
    else:
        if not to_vtt(src, dst):
            return None
        size = dst.stat().st_size
        # 统计条目
        n = dst.read_text(encoding="utf-8", errors="replace").count("-->")
        print(f"  [OK] {out_name}  {size/1024:.0f}KB  {n} 条字幕")

    return out_name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="字幕文件或目录")
    ap.add_argument("--id")
    ap.add_argument("--ep", type=int)
    ap.add_argument("--lang", default="zh")
    ap.add_argument("--label", default="中文")
    ap.add_argument("--match-by-name", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    src = Path(a.src)
    if not src.exists():
        sys.exit(f"[错误] 路径不存在：{src}")

    files = [src] if src.is_file() else sorted(
        p for p in src.iterdir() if p.suffix.lower() in SUB_EXT
    )
    if not files:
        sys.exit("[错误] 没找到字幕文件")

    idx = load_index()
    ok = fail = 0

    for f in files:
        print(f"\n处理 {f.name}")
        anime_id = a.id
        ep = a.ep

        if not anime_id and a.match_by_name:
            anime_id = guess_id_by_filename(f.name)
            if not anime_id:
                print("  [跳过] 无法从文件名推断 id，请用 --id 指定")
                fail += 1
                continue
            print(f"  推断 id: {anime_id}")

        if not anime_id:
            print("  [跳过] 缺少 --id")
            fail += 1
            continue

        # 目录模式下从文件名里找集号
        if ep is None and a.match_by_name:
            m = re.search(r"(?:ep|第|_)\s*(\d{1,4})", f.stem, re.I)
            if m:
                ep = int(m.group(1))

        out = process_one(f, anime_id, ep, a.label, a.force)
        if out:
            register(idx, anime_id, ep, out)
            ok += 1
        else:
            fail += 1

    save_index(idx)
    print(f"\n完成：成功 {ok}，失败 {fail}")
    print(f"清单：{INDEX}")
    print("\n下一步：")
    print("  python -m http.server 8792   # 本地预览，F12 看有无报错")
    print("  git add -A && git commit -m 'feat: 添加字幕' && git push")


if __name__ == "__main__":
    main()
