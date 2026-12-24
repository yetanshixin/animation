#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清理 VTT 字幕里的发布组水印条目（Remux:xxx / 字幕组署名 / 压制信息）"""
import re
import sys
from pathlib import Path

SUBS = Path(__file__).parent / "assets" / "subs"

# 命中任意一条即视为水印条目
WATERMARK_PAT = re.compile(
    r"Remux|字幕组|字幕製作|字幕制作|翻译[:：]|時間軸|时间轴|校對|校对|"
    r"压制|壓制|Encoded by|Subbed by|Sync by|www\.|http",
    re.I,
)


def parse_blocks(text):
    """把 VTT 拆成 (头部, [块...])"""
    lines = text.replace("\r\n", "\n").split("\n")
    head, blocks, cur = [], [], []
    seen_cue = False
    for ln in lines:
        if "-->" in ln:
            seen_cue = True
        if not seen_cue:
            head.append(ln)
        else:
            if ln.strip() == "":
                if cur:
                    blocks.append(cur)
                    cur = []
            else:
                cur.append(ln)
    if cur:
        blocks.append(cur)
    return head, blocks


def clean(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    head, blocks = parse_blocks(text)

    kept, removed = [], []
    for b in blocks:
        # 块： [时间行, 文本行...]
        body = " ".join(b[1:]) if len(b) > 1 else ""
        if WATERMARK_PAT.search(body):
            removed.append(body.strip()[:60])
            continue
        # 空文本块也去掉
        if not body.strip():
            continue
        kept.append(b)

    if not removed:
        return 0, 0

    out = "\n".join(head).rstrip() + "\n\n"
    for b in kept:
        out += "\n".join(b) + "\n\n"
    path.write_text(out, encoding="utf-8")
    return len(removed), len(kept)


def main():
    total_rm = 0
    changed = 0
    for f in sorted(SUBS.glob("*.vtt")):
        rm, kept = clean(f)
        if rm:
            print(f"[清理] {f.name:46s} 删除 {rm} 条水印，保留 {kept} 条")
            total_rm += rm
            changed += 1
    print(f"\n共清理 {changed} 个文件，删除 {total_rm} 条水印字幕")


if __name__ == "__main__":
    main()
