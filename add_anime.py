#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
加一部新动漫 —— 一条命令搞定数据文件 + 封面 + 索引登记

用法示例
--------
TV 番（多集，文件名 ep001.mp4 …）：
  python add_anime.py --id slamdunk --title "灌篮高手" --year 1993 --episodes 101 \
      --genres 热血,运动,校园 --tag v2 --file "ep{ep3}.mp4" --cover D:/封面/slamdunk.jpg

剧场版（单集）：
  python add_anime.py --id your-name-2016 --title "你的名字。" --year 2016 \
      --genres 奇幻,恋爱 --file "your-name-2016.mp4" --cover cover.jpg \
      --rating 8.4 --summary "少年少女交换身体的故事。"

只补封面（数据文件已存在）：
  python add_anime.py --id esper-mami --cover-only D:/mami/魔美.jpg

可选参数
--------
  --title-en      罗马音 / 英文名
  --season        春/夏/秋/冬
  --status        默认「已完结」
  --studio        默认「吉卜力工作室」，其他片子记得改
  --rating        0~10
  --summary       简介
  --featured      设为首页精选
  --kind          tv / movie，默认按集数自动判断
  --bgm-id        指定 Bangumi subject id 查集名（不填自动按标题+年份搜）
  --no-auto-titles TV 不自动查集名
  --force         覆盖已存在的数据文件
"""
import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).parent
ANIME_DIR = ROOT / "data" / "animes"
COVER_DIR = ROOT / "assets" / "cover"
INDEX = ANIME_DIR / "index.js"

COVER_W, COVER_H = 600, 840
BAN_W, BAN_H = 1280, 720


def fail(msg):
    print(f"[错误] {msg}")
    sys.exit(1)


def fit(img, w, h, blur_bg=False):
    if blur_bg:
        bg = img.copy().resize((w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
        fg = img.copy()
        fg.thumbnail((w, h), Image.LANCZOS)
        bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
        return bg
    ratio = max(w / img.width, h / img.height)
    nw, nh = int(img.width * ratio + 0.5), int(img.height * ratio + 0.5)
    r = img.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, (nh - h) // 3
    return r.crop((left, top, left + w, top + h))


def make_cover(src, slug):
    src = Path(src)
    if not src.exists():
        fail(f"封面文件不存在：{src}")
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    im = Image.open(src).convert("RGB")
    c = COVER_DIR / f"{slug}.jpg"
    b = COVER_DIR / f"{slug}-banner.jpg"
    fit(im, COVER_W, COVER_H).save(c, "JPEG", quality=88, optimize=True)
    fit(im, BAN_W, BAN_H, blur_bg=True).save(b, "JPEG", quality=86, optimize=True)
    print(f"[封面] {c.name}  {im.size[0]}x{im.size[1]} → {COVER_W}x{COVER_H}")
    print(f"[横幅] {b.name}  → {BAN_W}x{BAN_H}")


def register_in_index(filename):
    txt = INDEX.read_text(encoding="utf-8")
    m = re.search(r"window\.__ANIME_FILES__\s*=\s*\[(.*?)\];", txt, re.S)
    if not m:
        fail("index.js 里找不到 window.__ANIME_FILES__ 数组")
    files = re.findall(r'"([^"]+)"', m.group(1))
    if filename in files:
        print(f"[索引] 已存在，跳过：{filename}")
        return
    files.append(filename)
    files = sorted(set(files))
    block = "window.__ANIME_FILES__ = [\n" + "".join(f'  "{f}",\n' for f in files) + "];"
    txt = txt[: m.start()] + block + txt[m.end():]
    INDEX.write_text(txt, encoding="utf-8")
    print(f"[索引] 已登记 {filename}（当前共 {len(files)} 部）")


def js(v):
    return json.dumps(v, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--title")
    ap.add_argument("--title-en", default="")
    ap.add_argument("--year", type=int)
    ap.add_argument("--season", default="")
    ap.add_argument("--genres", default="")
    ap.add_argument("--status", default="已完结")
    ap.add_argument("--studio", default="吉卜力工作室")
    ap.add_argument("--rating", type=float)
    ap.add_argument("--summary", default="")
    ap.add_argument("--featured", action="store_true")
    ap.add_argument("--kind", choices=["tv", "movie"])
    ap.add_argument("--episodes", type=int, default=1)
    ap.add_argument("--tag", default="ghibli")
    ap.add_argument("--file", dest="file_tpl", default="")
    ap.add_argument("--cover", default="")
    ap.add_argument("--cover-only", default="")
    ap.add_argument("--bgm-id", type=int, help="Bangumi subject id（用于自动查 TV 集名）")
    ap.add_argument("--no-auto-titles", action="store_true", help="TV 不自动查集名")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    slug = a.id.strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug, re.I):
        fail("id 只能包含字母、数字和连字符")

    # 只补封面
    if a.cover_only:
        make_cover(a.cover_only, slug)
        return

    # 必填检查
    if not a.title:
        fail("缺少 --title")
    out_file = ANIME_DIR / f"{slug}.js"
    if out_file.exists() and not a.force:
        fail(f"{out_file.name} 已存在。要覆盖请加 --force")

    n = max(1, a.episodes)
    file_tpl = a.file_tpl or (f"{slug}-ep{{ep3}}.mp4" if n > 1 else f"{slug}.mp4")
    if n > 1 and not re.search(r"\{ep(2|3)?\}", file_tpl):
        fail(f"{n} 集但 --file 里没有 {{ep}}/{{ep2}}/{{ep3}} 占位符")
    if n == 1 and re.search(r"\{ep", file_tpl):
        print(f"[提示] 只有 1 集，但文件名模板含占位符：{file_tpl}")

    genres = [g.strip() for g in a.genres.replace("，", ",").split(",") if g.strip()]
    kind = a.kind or ("tv" if n > 1 else "movie")

    # TV 自动查集名（像封面一样自动处理；查不到则留给 fill_episode_titles.py --scan --fix）
    ep_titles = None
    if n > 1 and not a.no_auto_titles:
        try:
            from fill_episode_titles import fetch_episode_titles
            got = fetch_episode_titles(a.title, a.year, a.bgm_id, n)
            if got and all(got.get(i) for i in range(1, n + 1)):
                ep_titles = {str(i): got[i] for i in range(1, n + 1)}
                print(f"[集名] 已自动查到 {n} 集标题（Bangumi）")
            else:
                print("[提示] 没查到完整集名，之后可运行：python fill_episode_titles.py --scan --fix")
        except Exception as e:
            print(f"[提示] 自动查集名失败（{e}），之后可运行：python fill_episode_titles.py --scan --fix")

    lines = [
        f"/* {a.title} —— {a.title_en or a.title} ({a.year or ''})",
        f" * 封面按约定自动读取：assets/cover/{slug}.jpg（没有就回退占位图）*/",
        "registerAnime({",
        f'  "id": {js(slug)},',
        f'  "title": {js(a.title)},',
    ]
    if a.title_en:
        lines.append(f'  "titleRomaji": {js(a.title_en)},')
    if a.year:
        lines.append(f'  "year": {a.year},')
    if a.season:
        lines.append(f'  "season": {js(a.season)},')
    lines.append(f'  "genres": {js(genres)},')
    lines.append(f'  "status": {js(a.status)},')
    if a.rating is not None:
        lines.append(f'  "rating": {a.rating},')
    lines.append(f'  "studio": {js(a.studio)},')
    if a.summary:
        lines.append(f'  "summary": {js(a.summary)},')
    if a.featured:
        lines.append('  "featured": true,')
    lines.append('  "release": {')
    lines.append(f'    "tag": {js(a.tag)},')
    lines.append(f'    "file": {js(file_tpl)}')
    lines.append("  },")
    lines.append(f'  "episodeCount": {n},')
    if a.kind:
        lines.append(f'  "kind": {js(kind)},')
    if ep_titles:
        block = json.dumps(ep_titles, ensure_ascii=False, indent=2).replace("\n", "\n  ")
        lines.append(f'  "episodeTitles": {block}')
    elif n == 1:
        lines.append(f'  "episodeTitles": {{ "1": {js(a.title)} }}')
    lines.append("});")
    out_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[数据] {out_file.name}  ({kind}, {n} 集)")

    if a.cover:
        make_cover(a.cover, slug)
    else:
        print(f"[提示] 没给 --cover，封面请手动放到 assets/cover/{slug}.jpg")

    register_in_index(f"{slug}.js")
    print("\n完成。下一步：把视频按模板名传到 Release，然后推送。")


if __name__ == "__main__":
    main()
