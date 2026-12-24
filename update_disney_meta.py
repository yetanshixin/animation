#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 _disney_meta.json 的豆瓣元数据写进 141 部迪士尼合集的数据文件（genres/studio/rating/summary）"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
ANIME_DIR = ROOT / "data" / "animes"
PLAN = ROOT / "_disney_plan.json"
META = ROOT / "_disney_meta.json"

GENRE_MAP = {
    "爱情": "恋爱",
    "纪录片": "纪录",
    "儿童": "家庭",
    "歌舞": "音乐",
}

PIXAR = """toy-story-1995 a-bugs-life-1998 toy-story-2-1999 monsters-inc-2001 finding-nemo-2003 the-incredibles-2004 cars-2006 wall-e-2008 up-2009 toy-story-3-2010 cars-2-2011 brave-2012 monsters-university-2013 toy-story-of-terror-2013 inside-out-2015 the-good-dinosaur-2015 finding-dory-2016 cars-3-2017 coco-2017 soul-2020 luca-2021""".split()
WDAS = """alice-in-wonderland-1951 snow-white-and-the-seven-dwarfs-1937 fantasia-1940 pinocchio-1940 dumbo-1941 bambi-1942 cinderella-1950 peter-pan-1953 lady-and-the-tramp-1955 sleeping-beauty-1959 101-dalmatians-1961 the-sword-in-the-stone-1963 the-jungle-book-1967 the-aristocats-1970 robin-hood-1973 the-many-adventures-of-winnie-the-pooh-1977 the-rescuers-1977 the-fox-and-the-hound-1981 oliver-and-company-1988 the-little-mermaid-1989 beauty-and-the-beast-1991 aladdin-1992 the-lion-king-1994 pocahontas-1995 the-hunchback-of-notre-dame-1996 hercules-1997 mulan-1998 tarzan-1999 fantasia-2000 atlantis-the-lost-empire-2001 lilo-and-stitch-2002 treasure-planet-2002 brother-bear-2003 home-on-the-range-2004 chicken-little-2005 meet-the-robinsons-2007 bolt-2008 the-princess-and-the-frog-2009 tangled-2010 winnie-the-pooh-2011 wreck-it-ralph-2012 frozen-2013 big-hero-6-2014 frozen-fever-2015 zootopia-2016 moana-2016 olafs-frozen-adventure-2017 frozen-ii-2019 raya-and-the-last-dragon-2021""".split()
DTOON = """the-return-of-jafar-1994 aladdin-and-the-king-of-thieves-1996 beauty-and-the-beast-the-enchanted-christmas-1997 pocahontas-2-journey-to-the-new-world-1998 the-lion-king-ii-simbas-pride-1998 mickeys-once-upon-a-christmas-1999 an-extremely-goofy-movie-2000 the-little-mermaid-ii-return-to-the-sea-2000 the-tigger-movie-2000 lady-and-the-tramp-ii-scamps-adventure-2001 mickeys-magical-christmas-snowed-in-at-the-house-of-mouse-2001 cinderella-ii-dreams-come-true-2002 peter-pan-ii-return-to-neverland-2002 the-hunchback-of-notre-dame-ii-2002 101-dalmatians-2-patches-london-adventure-2003 piglets-big-movie-2003 the-jungle-book-2-2003 mulan-ii-2004 the-lion-king-iii-hakuna-matata-2004 winnie-the-pooh-springtime-with-roo-2004 poohs-heffalump-movie-2005 tarzan-ii-2005 the-emperors-new-groove-2-kronks-new-groove-2005 bambi-ii-2006 brother-bear-2-2006 the-fox-and-the-hound-2-2006 cinderella-iii-a-twist-in-time-2007 the-little-mermaid-iii-ariels-beginning-2008 tinker-bell-2008 tinker-bell-and-the-lost-treasure-2009 tinker-bell-and-the-great-fairy-rescue-2010 pixie-hollow-games-2011 tinker-bell-secret-of-the-wings-2012 planes-2013 tinker-bell-and-the-pirate-fairy-2014 planes-fire-and-rescue-2014 the-legend-of-the-neverbeast-2014""".split()
DREAMWORKS = """shrek-2001 shrek-2-2004 shrek-the-third-2007 shrek-forever-after-2010 how-to-train-your-dragon-2010 how-to-train-your-dragon-2-2014 how-to-train-your-dragon-the-hidden-world-2019 the-croods-2013 the-croods-a-new-age-2020""".split()
SONY = """hotel-transylvania-2012 hotel-transylvania-2-2015 hotel-transylvania-3-summer-vacation-2018""".split()
LIVE_ACTION = """mary-poppins-1964 bedknobs-and-broomsticks-1971 petes-dragon-1977 who-framed-roger-rabbit-1988 james-and-the-giant-peach-1996 enchanted-2007 a-christmas-carol-2009 alice-in-wonderland-2010 mars-needs-moms-2011 frankenweenie-2012 maleficent-2014 cinderella-2015 the-jungle-book-2016 alice-through-the-looking-glass-2016 mary-poppins-returns-2018 maleficent-mistress-of-evil-2019""".split()

STUDIO = {}
for _ids, _name in [
    (PIXAR, "皮克斯"),
    (WDAS, "迪士尼动画"),
    (DTOON, "迪士尼卡通工作室"),
    (DREAMWORKS, "梦工厂"),
    (SONY, "索尼动画"),
    (LIVE_ACTION, "迪士尼"),
]:
    for _i in _ids:
        STUDIO[_i] = _name
STUDIO.update({
    "coraline-2009": "莱卡工作室",
    "corpse-bride-2005": "华纳兄弟",
    "alice-in-wonderland-1933": "派拉蒙影业",
    "valiant-2005": "Vanguard Animation",
    "the-wild-2006": "C.O.R.E. 动画",
    "gnomeo-and-juliet-2011": "试金石影片",
})


def clean_summary(s):
    s = re.sub(r"\s+", " ", (s or "")).strip()
    if not s:
        return ""
    if len(s) <= 170:
        return s
    head = s[:180]
    cut = max(head.rfind("。"), head.rfind("！"), head.rfind("？"), head.rfind("."))
    if cut >= 60:
        return head[: cut + 1]
    return s[:165].rstrip() + "…"


def main():
    plan = json.load(open(PLAN, encoding="utf-8"))
    meta = json.load(open(META, encoding="utf-8"))
    done = missing = 0
    for p in plan:
        pid = p["id"]
        m = meta.get(pid)
        js_path = ANIME_DIR / f"{pid}.js"
        if not js_path.exists():
            print(f"[跳过] 数据文件不存在 {pid}")
            continue
        if not m or not m.get("_ok"):
            print(f"[缺失] {pid} {p['title']} ({p.get('_err')})")
            missing += 1
            continue
        genres = []
        for g in (m.get("genres") or []):
            g = GENRE_MAP.get(g, g)
            if g not in genres:
                genres.append(g)
        if not genres:
            genres = ["动画"]
        studio = STUDIO.get(pid, "迪士尼")
        summary = clean_summary(m.get("intro") or "")
        rating = m.get("rating")
        data = {
            "id": pid,
            "title": p["title"],
            "titleRomaji": p["titleEn"],
            "year": p["year"],
            "genres": genres,
            "status": "已完结",
        }
        if isinstance(rating, (int, float)) and rating > 0:
            data["rating"] = round(float(rating), 1)
        data["studio"] = studio
        if summary:
            data["summary"] = summary
        data["release"] = {"tag": "disney", "file": f"{pid}.mp4"}
        data["episodeCount"] = 1
        data["episodeTitles"] = {"1": p["title"]}
        code = (f'/* {p["title"]} —— {p["titleEn"]} ({p["year"]})\n'
                f' * 封面按约定自动读取：assets/cover/{pid}.jpg（没有就回退占位图）*/\n'
                f'registerAnime({json.dumps(data, ensure_ascii=False, indent=2)});\n')
        js_path.write_text(code, encoding="utf-8")
        done += 1
    print(f"完成 {done} 部，缺失元数据 {missing} 部")


if __name__ == "__main__":
    if hasattr(__import__("sys").stdout, "reconfigure"):
        __import__("sys").stdout.reconfigure(encoding="utf-8")
    main()
