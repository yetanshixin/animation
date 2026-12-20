#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TV 集名自动补齐：扫描 data/animes/*.js 里缺 episodeTitles 的 TV，自动查 Bangumi 并填回。

用法:
  python fill_episode_titles.py --scan                 # 只检查，列出缺集名的 TV
  python fill_episode_titles.py --scan --fix           # 自动查询并补齐所有缺集名的 TV
  python fill_episode_titles.py --id kengan-ashura-s1  # 补齐指定动漫（可选 --bgm-id 指定 Bangumi 条目）
  python fill_episode_titles.py --id xxx --bgm-id 123  # 直接指定 Bangumi subject id
  python fill_episode_titles.py --id xxx --titles "第1集|第2集|..."  # 手动给（按 | 分隔）

也供 add_anime.py 调用：fetch_episode_titles(query, year, bgm_id=None, count=None)
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
UA = {"User-Agent": "anime-site/1.0"}


def http_json(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except Exception as e:
            last = e
            time.sleep(2 + i * 2)
    raise RuntimeError(f"请求失败 {url}: {last}")


def to_simplified(s):
    try:
        from opencc import OpenCC
        return OpenCC("t2s").convert(s)
    except Exception:
        return s


def norm(s):
    return re.sub(r"[^0-9a-z一-鿿]", "", str(s or "").lower())


def search_bgm(query, year=None):
    """按标题搜 Bangumi（先动画 type=2，再特摄/三次元 type=6），返回按可信度排序的候选 [(score, id, name, name_cn, air_date)]"""
    qn = norm(query)
    out, seen = [], set()
    for typ in (2, 6):
        url = f"https://api.bgm.tv/search/subject/{urllib.parse.quote(query)}?type={typ}&responseGroup=small&max_results=20"
        try:
            d = http_json(url)
        except Exception:
            continue
        for x in d.get("list") or []:
            if x.get("id") in seen:
                continue
            seen.add(x.get("id"))
            nm = x.get("name") or ""
            cn = x.get("name_cn") or ""
            date = x.get("air_date") or ""
            score = 0
            # 名字归一后相等/互相包含都算对得上（「反叛的鲁路修」含「Code Geass」前缀）
            if qn and (qn == norm(nm) or qn == norm(cn) or qn in norm(nm) or qn in norm(cn)
                       or (len(qn) >= 4 and (norm(nm).endswith(qn) or norm(cn).endswith(qn)))):
                score += 10
            if year and date.startswith(str(year)):
                score += 6
            if cn:
                score += 1
            out.append((score, x.get("id"), nm, cn, date))
    out.sort(key=lambda t: -t[0])
    return out


def _is_end(e):
    return "ep" not in e and not e.get("name_cn") and not e.get("name")


def fetch_bgm_episodes(subject_id):
    """取 Bangumi 本篇（type=0）分集标题，返回 {sort: '标题'}，已去掉末尾的「总集数」空壳条目"""
    eps = []
    offset = 0
    while True:
        url = f"https://api.bgm.tv/v0/episodes?subject_id={subject_id}&type=0&limit=100&offset={offset}"
        d = http_json(url)
        data = d.get("data") or []
        eps.extend(data)
        total = d.get("total") or 0
        offset += len(data)
        if not data or offset >= total:
            break
    main = [e for e in eps if e.get("type", 0) == 0 and not _is_end(e)]
    main.sort(key=lambda e: (e.get("sort") or e.get("ep") or 0))
    titles = {}
    for e in main:
        idx = int(e.get("sort") or e.get("ep") or 0)
        if idx <= 0:
            continue
        t = (e.get("name_cn") or e.get("name") or "").strip()
        if t:
            titles[idx] = to_simplified(t)
    return titles


# 常见「第二季 / Part 2 / R2 / 第2季」等后缀：搜不到完整集数时尝试去掉后缀换条目
SEASON_SUFFIX = re.compile(
    r"\s*(第二季|第2季|第一季|第1季|season\s*\d+|s\d+|r2|part\s*\d+|ii|第\s*\d+\s*[季部])\s*$", re.I)

_detail_cache = {}


def _subject_detail(sid):
    if sid not in _detail_cache:
        try:
            _detail_cache[sid] = http_json(f"https://api.bgm.tv/v0/subjects/{sid}")
        except Exception:
            _detail_cache[sid] = {}
    return _detail_cache[sid]


def _name_match(query, x):
    qn = norm(query)
    if not qn:
        return False
    for cand in (x.get("name") or "", x.get("name_cn") or ""):
        cn = norm(cand)
        if not cn:
            continue
        if qn == cn or qn in cn or cn in qn:
            return True
    return False


def _date_of(x):
    d = (x.get("air_date") or "") or (_subject_detail(x.get("id")).get("date") or "")
    return d


def fetch_episode_titles(query=None, year=None, bgm_id=None, count=None, alt_query=None):
    """按标题（或 alt_query）/年份/指定 bgm 条号查分集标题。返回 {1: title, ...}，查不到返回 None。"""
    if bgm_id:
        sids = [int(bgm_id)]
    else:
        if not query:
            return None
        # 候选名单：全名匹配；带季数后缀时再补一份去掉后缀的基础名
        queries = [q for q in (query, alt_query) if q]
        m = SEASON_SUFFIX.search((query or "").strip())
        if m:
            base = query.strip()[:m.start()].strip()
            if base and base != query.strip():
                queries.append(base)
        cands, seen = [], set()
        for q in queries:
            for x in (search_bgm(q, None) or []):
                if x[1] in seen:
                    continue
                if _name_match(q, {"name": x[2], "name_cn": x[3]}) or _name_match(query, {"name": x[2], "name_cn": x[3]}):
                    seen.add(x[1])
                    cands.append((_date_of({"id": x[1], "air_date": x[4]}), x[1]))
        if not cands:
            print(f"[警告] Bangumi 没找到可靠匹配：{query}")
            return None
        # 年份过滤：允许当年和次年（季番拆分 Part 常跨年）；没年份信息的保留
        ok = []
        for d, sid in cands:
            if year and d and d[:4] not in (str(year), str(int(year) + 1)):
                continue
            ok.append((d or "9999", sid))
        ok.sort()
        sids = [sid for _, sid in ok]
        if not sids:
            print(f"[警告] Bangumi 候选年份对不上（{year}）：{query}")
            return None

    titles = {}
    total = 0
    for sid in sids:
        try:
            t = fetch_bgm_episodes(sid)
        except Exception as e:
            print(f"[警告] 取 Bangumi 分集失败 id={sid}: {e}")
            continue
        # 章节号从 1 开始的后续 Part：顺延接在后面
        offset = total if any(k in titles for k in t) else 0
        for k in sorted(t):
            titles.setdefault(offset + k, t[k])
        total = max(titles) if titles else total
        if count and len(titles) >= count:
            break
    if not titles:
        return None
    if count:
        if len(titles) < count:
            print(f"[警告] Bangumi 只凑到 {len(titles)} 集标题，少于需要的 {count} 集（{query}）")
            return None
        titles = {i: titles.get(i, "") for i in range(1, count + 1)}
    return titles


# ────────────────────────── 读写数据文件 ──────────────────────────
def parse_js(path):
    txt = path.read_text(encoding="utf-8")
    m = re.search(r"registerAnime\((\{.*\})\);?", txt, re.S)
    if not m:
        return None, None, txt
    return json.loads(m.group(1)), m.start(1), txt


def missing_titles(data):
    ec = int(data.get("episodeCount") or 0)
    if ec <= 1:
        return []
    et = data.get("episodeTitles") or {}
    bad = []
    for i in range(1, ec + 1):
        v = str(et.get(str(i), "")).strip()
        if not v or re.match(r"^第\s*\d+\s*集$", v):
            bad.append(i)
    return bad


def write_titles(path, data, start_idx, txt, titles, mode="missing"):
    ec = int(data.get("episodeCount") or 1)
    et = dict(data.get("episodeTitles") or {})
    if mode == "overwrite":
        et = {}
    for i in range(1, ec + 1):
        t = str(titles.get(i, titles.get(str(i), ""))).strip()
        if t and (mode == "overwrite" or not str(et.get(str(i), "")).strip() or re.match(r"^第\s*\d+\s*集$", str(et.get(str(i), "")).strip())):
            et[str(i)] = t
    data["episodeTitles"] = et
    head = txt[:start_idx - len("registerAnime(")]
    new = head + "registerAnime(" + json.dumps(data, ensure_ascii=False, indent=2) + ");\n"
    path.write_text(new, encoding="utf-8")


def list_animes():
    idx = INDEX.read_text(encoding="utf-8")
    files = [f for f in re.findall(r'"([^"]+\.js)"', idx) if (ANIME_DIR / f).exists()]
    out = []
    for f in files:
        p = ANIME_DIR / f
        data, start, txt = parse_js(p)
        if data:
            out.append((p, data, start, txt))
    return out


def fix_one(path, data, start, txt, bgm_id=None, query=None, year=None, titles_arg=None, force=False):
    ec = int(data.get("episodeCount") or 1)
    miss = missing_titles(data)
    if not miss and not force:
        return "ok-already"
    if titles_arg:
        parts = [x.strip() for x in titles_arg.split("|")]
        titles = {i + 1: t for i, t in enumerate(parts) if t}
    else:
        titles = fetch_episode_titles(query or data.get("title"), year or data.get("year"), bgm_id, ec)
    if not titles:
        print(f"[失败] {data.get('id')}：查不到集名")
        return "fail"
    write_titles(path, data, start, txt, titles, mode="overwrite" if force else "missing")
    left = missing_titles(json.loads(re.search(r"registerAnime\((\{.*\})\);?", path.read_text(encoding="utf-8"), re.S).group(1)))
    print(f"[OK] {data.get('id')}：补齐 {len(miss) or ec} 集，剩余缺 {len(left)} 集")
    return "ok"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="TV 集名自动补齐（Bangumi）")
    ap.add_argument("--scan", action="store_true", help="扫描缺集名的 TV")
    ap.add_argument("--fix", action="store_true", help="配合 --scan：自动查询并补齐")
    ap.add_argument("--id", help="只处理指定动漫 id")
    ap.add_argument("--bgm-id", type=int, help="Bangumi subject id（覆盖自动搜索）")
    ap.add_argument("--query", help="搜索关键词（默认用 data 里的 title）")
    ap.add_argument("--year", type=int, help="年份（默认用 data 里的 year）")
    ap.add_argument("--titles", help="手动指定集名，用 | 分隔")
    ap.add_argument("--force", action="store_true", help="覆盖已有集名")
    a = ap.parse_args()

    animes = list_animes()
    if a.id:
        targets = [x for x in animes if x[1].get("id") == a.id]
        if not targets:
            sys.exit(f"找不到动漫 id: {a.id}")
        p, data, start, txt = targets[0]
        r = fix_one(p, data, start, txt, a.bgm_id, a.query, a.year, a.titles, a.force)
        sys.exit(0 if r.startswith("ok") else 1)

    rows = []
    for p, data, start, txt in animes:
        miss = missing_titles(data)
        if miss:
            rows.append((p, data, start, txt, miss))
    print(f"TV 总数：{sum(1 for _, d, _, _ in animes if int(d.get('episodeCount') or 1) > 1)}；缺集名：{len(rows)}")
    for p, data, start, txt, miss in rows:
        print(f"  {data.get('id')}  共 {data.get('episodeCount')} 集，缺 {len(miss)} 集：{miss[:10]}{'...' if len(miss) > 10 else ''}")
    if a.scan and a.fix:
        ok = fail = 0
        for p, data, start, txt, miss in rows:
            r = fix_one(p, data, start, txt)
            if r.startswith("ok"): ok += 1
            else: fail += 1
        print(f"补齐完成：成功 {ok}，失败 {fail}")


if __name__ == "__main__":
    main()
