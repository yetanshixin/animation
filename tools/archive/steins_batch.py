#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命运石之门系列（第一季 25 集 + 第二季 25 集 + 剧场版）：
  python steins_batch.py plan      → 扫描文件生成 _steins_plan.json
  python steins_batch.py prepare   → 封面、内封字幕转 VTT、数据文件、索引
  python steins_batch.py transcode → 转 1080p H264/AAC MP4（断点续传）
  python steins_batch.py upload    → 上传到 3 个 Release（可重复续传）
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import transcode_any as T          # noqa: E402
import release_upload as RU        # noqa: E402
from add_anime import make_cover   # noqa: E402
from clean_subs import WATERMARK_PAT  # noqa: E402

BASE = Path(r"H:/[2024年9月修正] Steins;Gate 全集（第一季、第二季、剧场版 简繁中日双语内封字幕）")
OUT_DIR = ROOT / "_transcoded" / "steins"
PLAN = ROOT / "_steins_plan.json"
SUBS_DIR = ROOT / "assets" / "subs"
SUBS_INDEX = SUBS_DIR / "index.json"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
FF = T.FFMPEG
CREATE_NO_WINDOW = 0x08000000
MAX_BYTES = int(1.85 * 1024 ** 3)
VIDEO_KBPS = 3500

SERIES = [
    {
        "id": "steins-gate", "dir": "第一季", "tag": "steins-gate",
        "title": "命运石之门", "titleRomaji": "Steins;Gate", "year": 2011,
        "genres": ["科幻", "悬疑", "剧情"], "studio": "White Fox",
        "summary": "自称疯狂科学家的冈部伦太郎与伙伴们在秋叶原未来道具研究所，偶然发明了能向过去发送短信的“电话微波炉”。一次次世界线变动将他们卷入“机关”的追杀与牧濑红莉栖的死亡宿命，冈部只能不断穿越时间寻找拯救同伴的方法。",
        "episodeCount": 25, "file": "steins-gate-ep{ep3}.mp4",
        "cover": "第一季/10380_YwP4R.jpg", "kind": "tv",
    },
    {
        "id": "steins-gate-0", "dir": "第二季", "tag": "steins-gate-0",
        "title": "命运石之门 0", "titleRomaji": "Steins;Gate 0", "year": 2018,
        "genres": ["科幻", "悬疑", "剧情"], "studio": "White Fox",
        "summary": "在未能拯救牧濑红莉栖的 β 世界线上，冈部伦太郎背负着创伤放弃了改变过去，却在遇见搭载红莉栖记忆的人工智能“Amadeus”后，再次被卷入围绕时间机器、世界线与未来的战斗。",
        "episodeCount": 25, "file": "steins-gate-0-ep{ep3}.mp4",
        "cover": "第二季/129807_9VAi4.jpg", "kind": "tv",
    },
    {
        "id": "steins-gate-movie-2013", "dir": "剧场版", "tag": "steins-gate-movie-2013",
        "title": "命运石之门 负荷领域的既视感", "titleRomaji": "Steins;Gate: The Movie - Load Region of Deja Vu", "year": 2013,
        "genres": ["科幻", "悬疑", "剧情"], "studio": "White Fox",
        "summary": "在冈部伦太郎为拯救牧濑红莉栖反复穿越世界线之后，他的记忆开始出现缺失，逐渐从现实世界中被“抹去”。察觉到异变红莉栖决定独自穿越时间，去寻找并拯救那个为了大家付出一切的冈部。",
        "episodeCount": 1, "file": "steins-gate-movie-2013.mp4",
        "cover": "剧场版/23119_9qxMO.jpg", "kind": "movie",
    },
]

# 各类 ASS 样式
CN_INLINE = {"Default", "Default - up", "line"}
CN_SEP = {"op-CN", "ed - cn"}
JP_SEP = {"op - jp", "ed - jp", "Default - jp", "Default - jp - up"}


def parse_s1():
    out = []
    for f in sorted((BASE / "第一季").glob("*.mkv")):
        m = re.match(r"\[KissSub\]\[Steins;Gate\]\[(\d{2})\](?:\[[^\]]*\])*\s*(.+)\.mkv$", f.name)
        if not m:
            continue
        out.append({"ep": int(m.group(1)), "title": m.group(2).strip(), "path": str(f)})
    out.sort(key=lambda x: x["ep"])
    return out


def parse_s2():
    found = {}
    for f in sorted((BASE / "第二季").glob("*.mkv")):
        m = re.match(r"\[KissSub\]\[Steins;Gate0\]\[(\d{2}|SP)\](?:\[[^\]]*\])*\s*(.+)\.mkv$", f.name)
        if not m:
            continue
        key, title = m.group(1), m.group(2).strip()
        if key == "SP":
            ep = 25
        else:
            ep = int(key) + 1          # 00 → 1, 01 → 2 … 23 → 24
        found[ep] = {"ep": ep, "title": title, "path": str(f)}
    return [found[k] for k in sorted(found)]


def parse_movie():
    f = next((BASE / "剧场版").glob("*.mkv"))
    m = re.match(r"\[KissSub\]\[Steins;Gate\]\[TM\](?:\[[^\]]*\])*\s*(.+)\.mkv$", f.name)
    return [{"ep": 1, "title": m.group(1).strip() if m else "负荷领域的既视感", "path": str(f)}]


def build_plan():
    plan = {"series": []}
    parsers = {"第一季": parse_s1, "第二季": parse_s2, "剧场版": parse_movie}
    for s in SERIES:
        eps = parsers[s["dir"]]()
        if len(eps) != s["episodeCount"]:
            sys.exit(f"{s['id']} 集数不符：{len(eps)} != {s['episodeCount']}")
        items = []
        for e in eps:
            ep = e["ep"]
            if s["kind"] == "movie":
                out_name = s["file"]
                sub_stem = s["id"]
            else:
                out_name = s["file"].replace("{ep3}", f"{ep:03d}")
                sub_stem = out_name[:-4]
            items.append({
                "anime_id": s["id"], "ep": ep, "title": e["title"],
                "path": e["path"], "out_name": out_name,
                "sub_stem": sub_stem,
            })
        plan["series"].append({
            "meta": {k: s[k] for k in ("id", "tag", "title", "titleRomaji", "year",
                                       "genres", "studio", "summary", "episodeCount",
                                       "file", "kind")},
            "cover": str(BASE / s["cover"]),
            "items": items,
        })
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"plan: {sum(len(s['items']) for s in plan['series'])} 个视频")
    return plan


def load_plan():
    return json.loads(PLAN.read_text(encoding="utf-8"))


# ────────────────────────── 字幕 ──────────────────────────
def ass_time(s):
    m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)", s.strip())
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def ass_plain(raw):
    s = re.sub(r"\{[^}]*\}", "", raw)
    s = s.replace(r"\N", "\n").replace(r"\n", "\n").replace(r"\h", " ")
    lines = [ln.strip() for ln in s.split("\n")]
    return "\n".join(x for x in lines if x)


def vtt_time(t):
    ms = max(0, int(round(t * 1000)))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d}.{ms:03d}"


def probe_sub_tracks(src):
    out = subprocess.run([FF, "-hide_banner", "-i", str(src)],
                         capture_output=True, encoding="utf-8", errors="replace",
                         creationflags=CREATE_NO_WINDOW).stderr
    tracks = []
    for line in out.splitlines():
        m = re.search(r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\(([^)]+)\))?: Subtitle: (\w+)", line)
        if m:
            tracks.append((int(m.group(1)), m.group(3)))
    return tracks


def extract_ass(src, sidx, out_path):
    r = subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(src), "-map", f"0:{sidx}", "-c:s", "ass", "-f", "ass", str(out_path)],
                       capture_output=True, encoding="utf-8", errors="replace",
                       creationflags=CREATE_NO_WINDOW)
    return r.returncode == 0


def parse_ass_events(path):
    txt = path.read_text(encoding="utf-8", errors="replace")
    events = []
    for line in txt.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        p = line.split(",", 9)
        if len(p) < 10:
            continue
        st, en, style = ass_time(p[1]), ass_time(p[2]), p[3].strip()
        events.append((st, en, style, ass_plain(p[9])))
    return events


def is_traditional(events):
    """比较 t2s 简繁转换前后的差异，差异大的那条是繁体轨"""
    try:
        from opencc import OpenCC
        cc = OpenCC("t2s")
    except Exception:
        return "僅" in "".join(e[3] for e in events[:30])
    sample = "".join(e[3] for e in events[:120])
    diff = sum(1 for a, b in zip(sample, cc.convert(sample)) if a != b)
    return diff > len(sample) * 0.02


def events_to_cues(events):
    cues = []
    sep = {}   # (start, end) -> {"cn": [], "jp": []}
    for st, en, style, text in events:
        if en <= st or not text:
            continue
        if style in CN_INLINE:
            cues.append([st, en, text])
        elif style in CN_SEP or style in JP_SEP:
            key = (round(st, 2), round(en, 2))
            slot = sep.setdefault(key, {"cn": [], "jp": [], "t": (st, en)})
            slot["cn" if style in CN_SEP else "jp"].append(text)
        # 其余样式（mianze/title/pingmu/pmz 等）视为画面文字，不收
    for (_, _), slot in sep.items():
        lines = slot["cn"] + slot["jp"]
        if not lines:
            continue
        st, en = slot["t"]
        cues.append([st, en, "\n".join(lines)])
    cues.sort(key=lambda c: (c[0], c[1]))
    # 同一时间完全相同的文本去重
    out, seen = [], set()
    for st, en, text in cues:
        # 去掉制作组署名等水印行
        lines = [ln for ln in text.split("\n")
                 if ln.strip() and not WATERMARK_PAT.search(ln)]
        if not lines:
            continue
        key = (round(st, 2), round(en, 2), "\n".join(lines))
        if key in seen:
            continue
        seen.add(key)
        out.append((st, en, "\n".join(lines)))
    return out


def write_vtt(cues, dst):
    parts = ["WEBVTT\n"]
    for st, en, text in cues:
        parts.append(f"{vtt_time(st)} --> {vtt_time(en)}\n{text}\n")
    dst.write_text("\n".join(parts) + "\n", encoding="utf-8")


def prepare_subs(plan):
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    idx = json.loads(SUBS_INDEX.read_text(encoding="utf-8")) if SUBS_INDEX.exists() else {}
    tmp_dir = ROOT / "_steins_subs_tmp"
    tmp_dir.mkdir(exist_ok=True)
    ok = fail = 0
    for s in plan["series"]:
        aid = s["meta"]["id"]
        single = s["meta"]["kind"] == "movie"
        ep_map = {}
        for it in s["items"]:
            src = Path(it["path"])
            tracks = probe_sub_tracks(src)
            if len(tracks) < 2:
                print(f"[FAIL] 字幕轨不足 {src.name}: {tracks}")
                fail += 1
                continue
            extracted = []
            for si, (sidx, codec) in enumerate(tracks[:2]):
                ap = tmp_dir / f"{it['sub_stem']}_{si}.ass"
                if not extract_ass(src, sidx, ap):
                    extracted = []
                    break
                extracted.append((ap, parse_ass_events(ap)))
            if len(extracted) < 2:
                print(f"[FAIL] 抽取失败 {src.name}")
                fail += 1
                continue
            trad_flags = [is_traditional(ev) for _, ev in extracted]
            if trad_flags[0] == trad_flags[1]:
                # 回退：默认第二条是繁体
                order = [(extracted[0], False, "简日", ""), (extracted[1], True, "繁日", "-cht")]
            else:
                ti = 1 if trad_flags[1] else 0
                si = 1 - ti
                order = [(extracted[si], False, "简日", ""), (extracted[ti], True, "繁日", "-cht")]
            sub_list = []
            for (ap, ev), _trad, label, suffix in order:
                cues = events_to_cues(ev)
                fname = f"{it['sub_stem']}{suffix}.vtt"
                write_vtt(cues, SUBS_DIR / fname)
                sub_list.append({"src": fname, "label": label, "lang": "zh"})
                ok += 1
            if single:
                ep_map["1"] = sub_list
            else:
                ep_map[str(it["ep"])] = sub_list
            # 清理临时 ass
            for ap, _ in extracted:
                try:
                    ap.unlink()
                except OSError:
                    pass
        idx[aid] = ep_map
        print(f"[字幕] {aid}: {len(ep_map)} 集")
    SUBS_INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"字幕完成：{ok} 个 VTT，失败 {fail}")
    try:
        tmp_dir.rmdir()
    except OSError:
        pass


# ────────────────────────── 数据 / 封面 ──────────────────────────
def write_anime_js(s):
    m = s["meta"]
    data = {
        "id": m["id"], "title": m["title"], "titleRomaji": m["titleRomaji"],
        "year": m["year"], "genres": m["genres"], "status": "已完结",
        "studio": m["studio"], "summary": m["summary"],
        "release": {"tag": m["tag"], "file": m["file"]},
        "episodeCount": m["episodeCount"],
        "episodeTitles": {str(it["ep"]): it["title"] for it in s["items"]},
    }
    code = f'''/* {m["title"]} —— {m["titleRomaji"]} ({m["year"]})
 * 封面按约定自动读取：assets/cover/{m["id"]}.jpg */
registerAnime({json.dumps(data, ensure_ascii=False, indent=2)});
'''
    (ANIME_DIR / f'{m["id"]}.js').write_text(code, encoding="utf-8")


def update_index(ids):
    txt = INDEX.read_text(encoding="utf-8")
    m = re.search(r"window\.__ANIME_FILES__\s*=\s*\[(.*?)\];", txt, re.S)
    if not m:
        sys.exit("index.js 里找不到 __ANIME_FILES__")
    files = set(re.findall(r'"([^"]+)"', m.group(1)))
    files.update(f"{i}.js" for i in ids)
    files = sorted(files)
    block = "window.__ANIME_FILES__ = [\n" + "".join(f'  "{f}",\n' for f in files) + "];"
    txt = txt[:m.start()] + block + txt[m.end():]
    INDEX.write_text(txt, encoding="utf-8")
    print(f"index.js 已登记 {len(files)} 部")


def prepare():
    if not PLAN.exists():
        plan = build_plan()
    else:
        plan = load_plan()
    for s in plan["series"]:
        make_cover(s["cover"], s["meta"]["id"])
        write_anime_js(s)
    update_index([s["meta"]["id"] for s in plan["series"]])
    prepare_subs(plan)
    print("prepare 完成")


# ────────────────────────── 转码 ──────────────────────────
def target_kbps(dur):
    if dur <= 0:
        return 2000
    total = MAX_BYTES * 8 / dur / 1000
    v = int(min(total - 128, VIDEO_KBPS))
    return max(v, 600)


def transcode_cmd(src, dst, vidx, aidx, kbps, hwdec):
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error"]
    if hwdec:
        cmd += ["-c:v", hwdec]
    cmd += ["-i", str(src), "-map", f"0:{vidx}"]
    cmd += ["-map", f"0:{aidx}"] if aidx is not None else ["-an"]
    cmd += ["-sn", "-dn", "-map_chapters", "-1"]
    cmd += ["-vf", "format=yuv420p"]
    cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
            "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart", str(dst)]
    return cmd


def process_one(item, log, lock):
    src = item["path"]
    dst = OUT_DIR / item["out_name"]
    dur, codec, w, h, hdr = T.probe(src)
    if dst.exists() and abs(T.probe_duration(dst) - dur) <= 5:
        return "skip"
    vidx, tracks = T.probe_streams(src)
    pick = T.pick_audio(tracks)
    aidx = pick["idx"] if pick else None
    kbps = target_kbps(dur)
    hwdec = "hevc_cuvid" if codec == "hevc" else None
    t0 = time.time()
    cmd = transcode_cmd(src, dst, vidx, aidx, kbps, hwdec)
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                       creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0 and hwdec:
        cmd = transcode_cmd(src, dst, vidx, aidx, kbps, None)
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                           creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        Path("_trade_err.log").write_text(" ".join(cmd) + "\n\n" + (r.stderr or ""), encoding="utf-8")
        with lock:
            log(f"[FAIL] {item['out_name']}  {r.stderr[-300:]}")
        return "fail"
    with lock:
        log(f"[OK] {item['out_name']}  {dst.stat().st_size / 2**20:.0f}MB  "
            f"{(time.time() - t0) / 60:.1f}分  音轨#{aidx} {codec}->1080p {kbps}k")
    return "ok"


def transcode(workers=2, limit=0):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    plan = load_plan()
    items = [it for s in plan["series"] for it in s["items"]]
    if limit:
        items = items[:limit]
    log_path = ROOT / "_steins_tc.log"
    lock = threading.Lock()

    def log(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    log(f"=== 开始转码 {len(items)} 个，workers={workers} ===")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda it: process_one(it, log, lock), items))
    log(f"=== 转码结束 ok={results.count('ok')} skip={results.count('skip')} fail={results.count('fail')} ===")


# ────────────────────────── 上传 ──────────────────────────
def _api_retry(method, path, body=None, tries=6):
    for i in range(tries):
        try:
            return RU.api(method, path, body)
        except Exception as e:
            print(f"  [API WARN] {type(e).__name__}: {e} 重试 {i + 1}/{tries}", flush=True)
            time.sleep(5 * (i + 1))
    sys.exit(f"GitHub API 不可达: {path}")


def _raw_upload(upload_path, file_path, name, max_seconds=1800):
    import socket
    import ssl
    import urllib.parse
    size = os.path.getsize(file_path)
    sep = "&" if "?" in upload_path else "?"
    path = f"{upload_path}{sep}name={urllib.parse.quote(name)}"
    ctx = ssl.create_default_context()
    sock = socket.create_connection((RU.UPLOAD_IP, 443), timeout=30)
    tls = ctx.wrap_socket(sock, server_hostname=RU.UPLOAD_HOST)
    tls.settimeout(30)
    head = (
        f"POST {path} HTTP/1.1\r\n"
        f"Host: {RU.UPLOAD_HOST}\r\n"
        f"Authorization: token {RU.TOKEN}\r\n"
        "Accept: application/vnd.github+json\r\n"
        "User-Agent: anime-upload\r\n"
        "Content-Type: application/octet-stream\r\n"
        f"Content-Length: {size}\r\n"
        "Connection: close\r\n\r\n"
    ).encode()
    tls.sendall(head)
    sent, t0 = 0, time.time()
    with open(file_path, "rb") as f:
        while sent < size:
            buf = f.read(1 << 20)
            if not buf:
                break
            tls.sendall(buf)
            sent += len(buf)
            if sent % (200 << 20) < (1 << 20):
                print(f"    {sent / 2**20:.0f}/{size / 2**20:.0f} MB", flush=True)
            if time.time() - t0 > max_seconds:
                tls.close()
                raise TimeoutError(f"上传太慢：{sent / 2**20:.0f}/{size / 2**20:.0f}MB 用了 {time.time() - t0:.0f}s")
    tls.settimeout(180)
    raw = b""
    try:
        while True:
            d = tls.recv(65536)
            if not d:
                break
            raw += d
    except socket.timeout:
        pass
    tls.close()
    head_txt = raw.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace")
    code = int(head_txt.split()[1]) if head_txt.startswith("HTTP") else 0
    return code, raw[-300:].decode("utf-8", "replace")


def _list_assets(rel_id):
    out, page = [], 1
    while True:
        st, lst = _api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/{rel_id}/assets?per_page=100&page={page}")
        if not isinstance(lst, list) or not lst:
            break
        out.extend(lst)
        if len(lst) < 100:
            break
        page += 1
    return out


def upload_series(s, wait=False):
    m = s["meta"]
    tag = m["tag"]
    st, rel = _api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/tags/{tag}")
    if st != 200 or not isinstance(rel, dict):
        st, rel = _api_retry("POST", f"/repos/{RU.OWNER}/{RU.REPO}/releases", {
            "tag_name": tag, "name": m["title"],
            "body": f"{m['title']}（1080p，简日/繁日双字幕）",
            "draft": False, "prerelease": False,
        })
        if st >= 300:
            sys.exit(f"建 Release 失败: {st} {rel}")
        print("新建 Release:", rel.get("id"), flush=True)
    upload_path = re.sub(r"^https://[^/]+", "", rel["upload_url"].split("{")[0])
    items = s["items"]
    while True:
        assets = _list_assets(rel["id"])
        for a in assets:
            if a.get("state") != "uploaded":
                print(f"清理未完成资产 {a['name']} state={a.get('state')}", flush=True)
                _api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
        existing = {a["name"] for a in assets if a.get("state") == "uploaded"}
        print(f"[{time.strftime('%H:%M:%S')}] {tag}: 已有 assets {len(existing)}/{len(items)}", flush=True)
        if len(existing) >= len(items):
            print(f"{tag} 全部上传完成", flush=True)
            return
        if any(a.get("state") != "uploaded" for a in assets):
            time.sleep(3)
            continue
        pending = 0
        for it in items:
            name = it["out_name"]
            if name in existing:
                continue
            f = OUT_DIR / name
            if not f.exists():
                pending += 1
                continue
            size = f.stat().st_size
            print(f"上传 {name} ({size / 2**20:.0f}MB)...", flush=True)
            t0, ok = time.time(), False
            for attempt in range(1, 4):
                try:
                    code, resp = _raw_upload(upload_path, str(f), name)
                except Exception as e:
                    print(f"  [WARN] {type(e).__name__}: {e} 重试 {attempt}/3", flush=True)
                    time.sleep(8)
                    continue
                if code < 300:
                    print(f"  [OK] {name}  {(time.time() - t0) / 60:.1f}分", flush=True)
                    existing.add(name)
                    ok = True
                    break
                print(f"  [WARN] {code}: {resp[:160]} 重试 {attempt}/3", flush=True)
                time.sleep(8)
            if not ok:
                print(f"  [FAIL] {name}", flush=True)
        if not wait:
            print(f"{tag} 上传批次结束；尚未产出 {pending} 个", flush=True)
            return
        print(f"{tag} 本轮结束；尚未产出 {pending} 个，120s 后重试", flush=True)
        time.sleep(120)


def upload_all(wait=False):
    plan = load_plan()
    for s in plan["series"]:
        upload_series(s, wait)
    print("全部上传完成", flush=True)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "prepare", "transcode", "upload"])
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--wait", action="store_true")
    a = ap.parse_args()
    if a.cmd == "plan":
        build_plan()
    elif a.cmd == "prepare":
        prepare()
    elif a.cmd == "transcode":
        transcode(a.workers, a.limit)
    elif a.cmd == "upload":
        upload_all(a.wait)
