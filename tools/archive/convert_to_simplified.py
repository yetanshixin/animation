#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把动漫数据里的繁体/日文/英文标题与简介统一转成简体中文

用法：
  python convert_to_simplified.py          # 预览，不写文件
  python convert_to_simplified.py --write   # 实际写入

规则：
  · title / episodeTitles / summary 走 opencc t2s（繁→简）
  · 日文假名保留（片名可能是日文原名，强行转换会出错）
  · titleRomaji（英文/罗马音）不动
  · 只替换字符串值，不动 key 和代码结构
"""
import argparse
import re
import sys
from pathlib import Path

try:
    from opencc import OpenCC
except ImportError:
    sys.exit("需要先安装：pip install opencc-python-reimplemented")

ANIME_DIR = Path(__file__).parent / "data" / "animes"
CC = OpenCC("t2s")


def has_kana(s):
    """含日文假名则跳过转换（避免把日文片名转坏）"""
    return bool(re.search(r"[぀-ゟ゠-ヿ]", s))


def conv(s):
    if not isinstance(s, str) or not s.strip():
        return s
    if has_kana(s):
        return s
    return CC.convert(s)


def process_file(path: Path, write: bool):
    text = path.read_text(encoding="utf-8")
    orig = text
    changes = []

    # title: "xxx"
    def repl_title(m):
        old = m.group(2)
        new = conv(old)
        if new != old:
            changes.append(("title", old, new))
        return f'{m.group(1)}"{new}"'

    text = re.sub(r'("title"\s*:\s*)"([^"]*)"', repl_title, text)

    # summary: "xxx"
    def repl_summary(m):
        old = m.group(2)
        new = conv(old)
        if new != old:
            changes.append(("summary", old[:20] + "...", new[:20] + "..."))
        return f'{m.group(1)}"{new}"'

    text = re.sub(r'("summary"\s*:\s*)"([^"]*)"', repl_summary, text)

    # episodeTitles: { "1": "xxx", ... }
    def repl_eps(m):
        body = m.group(1)
        def one(mm):
            old = mm.group(2)
            new = conv(old)
            if new != old:
                changes.append(("episodeTitles", old, new))
            return f'{mm.group(1)}"{new}"'
        return "{" + re.sub(r'("[^"]*"\s*:\s*)"([^"]*)"', one, body) + "}"

    text = re.sub(r'"episodeTitles"\s*:\s*\{(.*?)\}', lambda m: '"episodeTitles": ' + repl_eps(m), text, flags=re.S)

    if changes and write and text != orig:
        path.write_text(text, encoding="utf-8")
    return changes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    total = 0
    for f in sorted(ANIME_DIR.glob("*.js")):
        if f.name == "index.js":
            continue
        changes = process_file(f, a.write)
        if changes:
            print(f"\n[{f.name}]")
            for field, old, new in changes:
                print(f"  {field}: {old} → {new}")
            total += len(changes)

    mode = "已写入" if a.write else "预览（加 --write 才写入）"
    print(f"\n共 {total} 处改动，{mode}")


if __name__ == "__main__":
    main()
