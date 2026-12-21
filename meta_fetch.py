#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""元数据自动查询：按标题+年份查豆瓣（评分/简介/海报）与 Bangumi（集名/海报），生成 data 文件。

用法：
  python meta_fetch.py --id mob-psycho-100 --title "灵能百分百" --year 2016
  python meta_fetch.py --id xxx --title "xxx" --year 2020 --cover-bgm   # 封面用 Bangumi 图
  python meta_fetch.py --id xxx --title "xxx" --cover-douban            # 封面用豆瓣图

输出（标准输出 JSON）：
  { title, year, rating, summary, cover, backgrounds, douban_id, bgm_id, genres }
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request

UA_M = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
UA_IPH = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}
UA_BGM = {"User-Agent": "anime-site/1.0"}

GENRE_MAP = {"爱情": "恋爱", "纪录片": "纪录", "儿童": "家庭", "歌舞": "音乐", "动画": None}


def fetch_json(url, headers=None, tries=3, timeout=20):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers or UA_M)
            raw = urllib.request.urlopen(req, timeout=timeout).read()
            return json.loads(raw)
        except Exception as e:
            last = e
            time.sleep(1.5 + i * 1.5)
    raise RuntimeError(f"请求失败 {url}: {last}")


def to_simplified(s):
    try:
        from opencc import OpenCC
        return OpenCC("t2s").convert(s)
    except Exception:
        return s


# ────────────────────────── 豆瓣 ──────────────────────────
def douban_suggest(title):
    url = "https://movie.douban.com/j/subject_suggest?q=" + urllib.parse.quote(title)
    try:
        res = fetch_json(url, headers={**UA_M, "Referer": "https://movie.douban.com/"}, tries=2)
    except Exception:
        return []
    return res if isinstance(res, list) else []


def douban_detail(sid):
    url = f"https://m.douban.com/rexxar/api/v2/movie/{sid}?for_mobile=1"
    try:
        return fetch_json(url, headers={**UA_IPH, "Referer": f"https://m.douban.com/movie/subject/{sid}/"}, tries=2)
    except Exception:
        return None


def pick_douban(title, year=None, max_candidates=4):
    """按标题搜豆瓣，拿详情，返回最匹配的 {id,title,year,rating,summary,cover,genres,durations}"""
    cands = douban_suggest(title)
    out = []
    for x in cands[:8]:
        sid = str(x.get("id") or "")
        if not sid:
            continue
        d = douban_detail(sid)
        if not d:
            continue
        t = to_simplified(d.get("title") or x.get("title") or "")
        y = d.get("year") or x.get("year") or ""
        # 片名匹配：归一后相等或互相包含
        ok_name = (t == title) or (title in t) or (t in title) or bool(re.search(r"[一-鿿]", t))
        if not ok_name:
            continue
        score = 0
        if t == title:
            score += 10
        elif title in t or t in title:
            score += 6
        if year and str(year) == str(y):
            score += 10
        elif year and str(y) and abs(int(y) - int(year)) <= 1:
            score += 3
        out.append((score, {
            "douban_id": sid, "douban_title": t, "year": int(y) if str(y).isdigit() else None,
            "rating": (d.get("rating") or {}).get("value"),
            "summary": (d.get("intro") or "").replace("\n", " ").strip(),
            "cover": (d.get("pic") or {}).get("large") or "",
            "genres": d.get("genres") or [],
            "durations": d.get("durations") or [],
        }))
        if len(out) >= max_candidates:
            break
    out.sort(key=lambda t: -t[0])
    return out[0][1] if out else None


# ────────────────────────── Bangumi ──────────────────────────
def bgm_search(title, year=None):
    out, seen = [], set()
    for typ in (2, 6):
        url = f"https://api.bgm.tv/search/subject/{urllib.parse.quote(title)}?type={typ}&responseGroup=small&max_results=10"
        try:
            d = fetch_json(url, headers=UA_BGM, tries=2)
        except Exception:
            continue
        for x in d.get("list") or []:
            if x.get("id") in seen:
                continue
            seen.add(x.get("id"))
            nm, cn = x.get("name") or "", x.get("name_cn") or ""
            score = 0
            if title.strip() and (title in nm or title in cn or cn in title or nm in title):
                score += 10
            if year and (x.get("air_date") or "").startswith(str(year)):
                score += 6
            out.append((score, x))
    out.sort(key=lambda t: -t[0])
    return [x for s, x in out if s >= 6]


def bgm_detail(sid):
    try:
        return fetch_json(f"https://api.bgm.tv/v0/subjects/{sid}", headers=UA_BGM, tries=2)
    except Exception:
        return None


def bgm_episodes(sid):
    eps, offset = [], 0
    while True:
        try:
            d = fetch_json(f"https://api.bgm.tv/v0/episodes?subject_id={sid}&type=0&limit=100&offset={offset}",
                           headers=UA_BGM, tries=2)
        except Exception:
            break
        data = d.get("data") or []
        eps.extend(data)
        offset += len(data)
        if not data or offset >= (d.get("total") or 0):
            break
    main = [e for e in eps if e.get("type", 0) == 0 and not ("ep" not in e and not e.get("name") and not e.get("name_cn"))]
    main.sort(key=lambda e: (e.get("sort") or e.get("ep") or 0))
    out = {}
    for e in main:
        idx = int(e.get("sort") or e.get("ep") or 0)
        t = (e.get("name_cn") or e.get("name") or "").strip()
        if idx > 0 and t:
            out[idx] = to_simplified(t)
    return out


def pick_bgm(title, year=None):
    cands = bgm_search(title, year)
    if not cands:
        return None
    cands.sort(key=lambda x: -(sum(1 for k in ("air_date",) if (x.get(k) or "").startswith(str(year or ""))) * 6
                              + (10 if (x.get("name_cn") == title or x.get("name") == title) else 0)))
    x = cands[0]
    sid = x["id"]
    d = bgm_detail(sid) or {}
    eps = bgm_episodes(sid)
    return {
        "bgm_id": sid, "bgm_name": x.get("name") or "",
        "bgm_name_cn": x.get("name_cn") or d.get("name_cn") or "",
        "bgm_date": d.get("date") or x.get("air_date") or "",
        "bgm_rating": (d.get("rating") or {}).get("score"),
        "bgm_summary": (d.get("summary") or "").strip(),
        "bgm_image": (d.get("images") or {}).get("large") or "",
        "bgm_genres": [t.get("name") for t in (d.get("tags") or [])[:8]],
        "episodes": eps,
        "ep_count": len(eps),
    }


def clean_genres(genres):
    out = []
    for g in genres:
        g = GENRE_MAP.get(g, g)
        if g and g not in out:
            out.append(g)
    return out


def fetch_meta(title, year=None, prefer_cover="douban"):
    res = {"title": title, "year": year}
    db = pick_douban(title, year)
    if db:
        res.update({
            "douban_id": db["douban_id"], "rating": db["rating"],
            "summary": db["summary"], "genres": clean_genres(db["genres"]),
            "durations": db["durations"],
        })
        if prefer_cover == "douban" and db.get("cover"):
            res["cover"] = db["cover"]
    bg = pick_bgm(title, year)
    if bg:
        res.update({
            "bgm_id": bg["bgm_id"], "episodes": bg["episodes"],
            "bgm_name": bg["bgm_name"], "bgm_name_cn": bg["bgm_name_cn"],
            "bgm_rating": bg["bgm_rating"], "bgm_image": bg["bgm_image"],
        })
        if prefer_cover == "bgm" and bg.get("bgm_image"):
            res["cover"] = bg["bgm_image"]
        if not res.get("genres") and bg.get("bgm_genres"):
            res["genres"] = clean_genres(bg["bgm_genres"])
        if not res.get("rating") and bg.get("bgm_rating"):
            res["rating"] = bg["bgm_rating"]
        if not res.get("summary") and bg.get("bgm_summary"):
            res["summary"] = bg["bgm_summary"]
    return res


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="按标题+年份查豆瓣/Bangumi 元数据")
    ap.add_argument("--title", required=True)
    ap.add_argument("--year", type=int)
    ap.add_argument("--cover", choices=["douban", "bgm"], default="douban")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args()
    meta = fetch_meta(a.title, a.year, a.cover)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
