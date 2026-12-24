#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据校验（CI / 本地均可跑）：python tools/validate_data.py

检查项：
  1. data/animes/index.js 登记的每个文件存在；data/animes/ 下每个数据文件都已在索引登记
  2. 每部动漫：必填字段、id 字符集与唯一性、release.tag/file 模板与 episodeCount 匹配
  3. 封面 assets/cover/<id>.jpg 存在
  4. data/durations.js 覆盖每一部动漫（RT 总时长）
  5. assets/subs/index.json 引用的每个 vtt 文件存在
  6. series 字段若存在，同系列至少 2 部
有错误时退出码 1，页面/CI 显示红字。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANIME_DIR = ROOT / "data" / "animes"
COVER_DIR = ROOT / "assets" / "cover"
SUBS_INDEX = ROOT / "assets" / "subs" / "index.json"
DURATIONS = ROOT / "data" / "durations.js"

errors = []
warns = []


def read_anime(path: Path):
    t = path.read_text(encoding="utf-8")
    m = re.search(r"registerAnime\((\{.*\})\);?\s*$", t, re.S)
    if not m:
        errors.append(f"{path.name}: 找不到 registerAnime({{...}}) 调用")
        return None
    try:
        return json.loads(m.group(1))
    except Exception as e:
        errors.append(f"{path.name}: JSON 解析失败：{e}")
        return None


def main():
    # 1) 索引一致性
    idx_file = ANIME_DIR / "index.js"
    idx_txt = idx_file.read_text(encoding="utf-8")
    mi = re.search(r"window\.__ANIME_FILES__\s*=\s*\[(.*?)\];", idx_txt, re.S)
    listed = re.findall(r'"([^"]+\.js)"', mi.group(1)) if mi else []
    listed_set = set(listed)
    all_files = {p.name for p in ANIME_DIR.glob("*.js") if p.name != "index.js"}
    for f in sorted(listed_set - all_files):
        errors.append(f"index.js 登记了不存在的文件：{f}")
    for f in sorted(all_files - listed_set):
        errors.append(f"data/animes/{f} 未在 index.js 登记")

    animes = {}
    for name in sorted(all_files):
        d = read_anime(ANIME_DIR / name)
        if not d:
            continue
        aid = d.get("id")
        if not aid:
            errors.append(f"{name}: 缺少 id")
            continue
        animes[aid] = d
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", aid):
            errors.append(f"{aid}: id 只能小写字母/数字/连字符")
        if f"{aid}.js" != name:
            warns.append(f"{name}: 文件名与 id 不一致（{aid}.js 建议）")
        # 2) release 模板
        rel = d.get("release") or {}
        f = rel.get("file") or ""
        n = int(d.get("episodeCount") or len(d.get("episodes") or []) or 0)
        if not f:
            errors.append(f"{aid}: 缺少 release.file")
        else:
            has_tpl = re.search(r"\{ep(2|3)?\}", f) is not None
            if n > 1 and not has_tpl:
                errors.append(f"{aid}: {n} 集但 release.file 没有 {{ep}} 占位符")
            if n == 1 and has_tpl:
                warns.append(f"{aid}: 单集但 release.file 使用了占位符")
            for bad in re.findall(r"\{[^}]*\}", f):
                if bad not in ("{ep}", "{ep2}", "{ep3}"):
                    errors.append(f"{aid}: release.file 未知占位符 {bad}")
        if not rel.get("tag"):
            errors.append(f"{aid}: 缺少 release.tag")
        # 3) 封面
        if not (COVER_DIR / f"{aid}.jpg").exists():
            errors.append(f"{aid}: 缺少封面 assets/cover/{aid}.jpg")
        # 集数
        if n < 1:
            errors.append(f"{aid}: episodeCount 必须 >= 1")
        if d.get("genres") is not None and not isinstance(d.get("genres"), list):
            errors.append(f"{aid}: genres 必须是数组")

    # 4) durations 覆盖
    if DURATIONS.exists():
        dtxt = DURATIONS.read_text(encoding="utf-8")
        dkeys = set(re.findall(r'"([^"]+)":\s*\d+', dtxt))
        for aid in sorted(animes):
            if aid not in dkeys:
                warns.append(f"{aid}: data/durations.js 缺少总时长")
    else:
        errors.append("缺少 data/durations.js")

    # 5) 字幕索引引用的文件存在
    if SUBS_INDEX.exists():
        try:
            subs = json.loads(SUBS_INDEX.read_text(encoding="utf-8"))
        except Exception as e:
            errors.append(f"assets/subs/index.json 解析失败：{e}")
            subs = {}
        for aid, val in subs.items():
            def walk(v):
                if isinstance(v, str):
                    p = ROOT / "assets" / "subs" / v if not v.startswith("assets/") else ROOT / v
                    if not p.exists():
                        errors.append(f"字幕文件不存在：{aid} → {v}")
                elif isinstance(v, dict):
                    if "src" in v:
                        walk(v["src"])
                    else:
                        for x in v.values():
                            walk(x)
                elif isinstance(v, list):
                    for x in v:
                        walk(x)
            walk(val)
    else:
        warns.append("缺少 assets/subs/index.json")

    # 6) series 分组
    series = {}
    for aid, d in animes.items():
        if d.get("series"):
            series.setdefault(d["series"], []).append(aid)
    for key, ids in series.items():
        if len(ids) < 2:
            warns.append(f"series「{key}」只有 1 部：{ids}")

    print(f"动漫 {len(animes)} 部 | 错误 {len(errors)} | 提示 {len(warns)}")
    for e in errors:
        print("  [错误]", e)
    for w in warns[:40]:
        print("  [提示]", w)
    if len(warns) > 40:
        print(f"  … 另有 {len(warns) - 40} 条提示")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
