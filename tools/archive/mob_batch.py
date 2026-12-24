#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""灵能百分百 S1(12) + S2(13) + OVA(1) + S3(12) 上传（4K HEVC 源 → 2160p H.264）：
  python mob_batch.py plan      → 生成 _mob_plan.json
  python mob_batch.py prepare   → 封面、字幕 VTT、数据文件、索引
  python mob_batch.py run       → 转码 2160p + 边完成边上传（断点续传）
  python mob_batch.py upload    → 只补传已完成
"""
import argparse
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import transcode_any as T          # noqa: E402
import release_upload as RU        # noqa: E402
from add_anime import make_cover   # noqa: E402

BASE = Path(r"D:/download/L-灵能百分百4K")
S1_DIR = BASE / "灵能百分百 I"
S2_DIR = BASE / "灵能百分百 II"
S3_DIR = BASE / "灵能百分百 III"
OUT_DIR = ROOT / "_transcoded" / "mob"
DONE_DIR = OUT_DIR / "_done"
PLAN = ROOT / "_mob_plan.json"
STATE = ROOT / "_mob_state.json"
LOG = ROOT / "_mob_run.log"
SUBS_DIR = ROOT / "assets" / "subs"
SUBS_INDEX = SUBS_DIR / "index.json"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
TITLES = ROOT / "_mob_titles.json"
FF = T.FFMPEG
CNW = 0x08000000
BUDGET = int(1.80 * 1024 ** 3)
LIMIT = int(1.85 * 1024 ** 3)
VIDEO_KBPS = 5000

SERIES = [
    {
        "id": "mob-psycho-100", "tag": "mob-psycho-100",
        "title": "灵能百分百", "titleRomaji": "Mob Psycho 100", "year": 2016,
        "genres": ["超能力", "搞笑", "校园", "动作"],
        "studio": "BONES", "rating": 9.4,
        "summary": "平凡的中学二年级少年影山茂夫，因其微弱的存在感与名字谐音被周遭称为「龙套」，但不起眼的他其实是强大的天生超能力者。他在巧舌如簧的灵能力者灵幻新隆手下帮忙驱灵，一边压抑着力量，一边在青春与麻烦中成长。",
        "episodeCount": 12, "file": "mob-psycho-100-ep{ep3}.mp4",
        "cover": str(ROOT / "_mob_s1_db.jpg"), "season": "s1", "dir": S1_DIR,
        "subs": S1_DIR / "字幕备份",
    },
    {
        "id": "mob-psycho-100-s2", "tag": "mob-psycho-100-s2",
        "title": "灵能百分百 第二季", "titleRomaji": "Mob Psycho 100 II", "year": 2019,
        "genres": ["超能力", "搞笑", "校园", "动作"],
        "studio": "BONES", "rating": 9.5,
        "summary": "想要过普通生活的中学二年生影山茂夫，通称「龙套」。拥有比任何人都要强大超能力的他，与师父灵幻新隆一起处理灵异委托；随着青春期感情静静累积，神秘组织「爪」再度现身，少年的命运迎来新的波澜。",
        "episodeCount": 14, "file": "mob-psycho-100-s2-ep{ep3}.mp4",
        "cover": str(ROOT / "_mob_s2_cover.jpg"), "season": "s2", "dir": S2_DIR,
        "subs": S2_DIR / "字幕备份",
    },
    {
        "id": "mob-psycho-100-s3", "tag": "mob-psycho-100-s3",
        "title": "灵能百分百 第三季", "titleRomaji": "Mob Psycho 100 III", "year": 2022,
        "genres": ["超能力", "搞笑", "校园", "动作"],
        "studio": "BONES", "rating": 9.5,
        "summary": "当某种数值来到「100」时，就会爆发的少年——龙套。外表极为普通，却是个强悍的超能力者。在神棍师父灵幻新隆经营的灵能咨询所帮忙处理委托的日子里，他所希望的安稳生活会到来吗？",
        "episodeCount": 12, "file": "mob-psycho-100-s3-ep{ep3}.mp4",
        "cover": str(ROOT / "_mob_s3_cover.jpg"), "season": "s3", "dir": S3_DIR,
        "subs": S3_DIR / "字幕备份",
    },
]

# 字幕样式归类
S1_CN_INLINE = {"Default"}
S1_CN_SEP = {"OPC", "EDC", "INC"}
S1_JP_SEP = {"OPJ", "EDJ", "INJ"}

S2_CN_INLINE = {"Default", "Default - UP", "Default - UP2", "Default - UP3"}
S2_CN_SEP = {"MobS2-OP-CHT", "MobS2-OP(2)-CHT", "MobS2-ED-CH"}
S2_JP_SEP = {"MobS2-OP-UP", "MobS2-OP(2)-UP", "MobS2-ED-JP"}

OVA_CN_INLINE = {"Main", "Flashback", "Flashback_Italics", "Italics", "Default"}

S3_CN_INLINE = {"Default"}


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ────────────────────────── 字幕解析 ──────────────────────────
def read_ass_text(path):
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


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


def ass_to_cues(path, inline_set, cn_sep=frozenset(), jp_sep=frozenset()):
    txt = read_ass_text(path)
    cues = []
    sep = {}
    for line in txt.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        p = line.split(",", 9)
        if len(p) < 10:
            continue
        st, en, style = ass_time(p[1]), ass_time(p[2]), p[3].strip()
        if en <= st:
            continue
        text = ass_plain(p[9])
        if not text:
            continue
        if style in inline_set:
            cues.append([st, en, text])
        elif style in cn_sep or style in jp_sep:
            key = (round(st, 2), round(en, 2))
            slot = sep.setdefault(key, {"cn": [], "jp": [], "t": (st, en)})
            lines = [x.strip() for x in text.split("\n") if x.strip()]
            (slot["cn"] if style in cn_sep else slot["jp"]).extend(lines)
    for slot in sep.values():
        lines = slot["cn"] + slot["jp"]
        if lines:
            cues.append([slot["t"][0], slot["t"][1], "\n".join(lines)])
    cues.sort(key=lambda c: (c[0], c[1]))
    out, seen = [], set()
    for st, en, text in cues:
        key = (round(st, 2), round(en, 2), text)
        if key in seen:
            continue
        seen.add(key)
        out.append((st, en, text))
    return out


def write_vtt(cues, dst):
    parts = ["WEBVTT\n"]
    for st, en, text in cues:
        parts.append(f"{vtt_time(st)} --> {vtt_time(en)}\n{text}\n")
    dst.write_text("\n".join(parts) + "\n", encoding="utf-8")


# ────────────────────────── plan ──────────────────────────
def build_plan():
    plan = {"series": []}
    titles = json.loads(TITLES.read_text(encoding="utf-8"))
    for s in SERIES:
        items = []
        if s["season"] == "s1":
            ass_map = {}
            for af in s["subs"].glob("S01E*.ass"):
                am = re.search(r"S01E0?(\d+)\.ass$", af.name)
                if am:
                    ass_map[int(am.group(1))] = af
            for f in sorted(s["dir"].glob("S01E*.mkv")):
                m = re.search(r"S01E(\d+)", f.name)
                ep = int(m.group(1))
                items.append({"tag": s["tag"], "ep": ep, "title": titles["s1"][ep - 1],
                              "name": s["file"].replace("{ep3}", f"{ep:03d}"),
                              "src": str(f), "ass": str(ass_map[ep])})
            items.sort(key=lambda x: x["ep"])
        elif s["season"] == "s2":
            for f in sorted(s["dir"].glob("*.mkv")):
                m = re.match(r"\[(\d+|OVA)\]\.mkv$", f.name)
                if not m:
                    continue
                key = m.group(1)
                if key == "OVA":
                    ep = 14
                    title = "OVA ～第一回灵能相谈所犒劳旅行～"
                else:
                    ep = int(key)
                    title = titles["s2"][ep - 1]
                items.append({"tag": s["tag"], "ep": ep, "title": title,
                              "name": s["file"].replace("{ep3}", f"{ep:03d}"),
                              "src": str(f), "ass": str(s["subs"] / f"[{key}].ass")})
            items.sort(key=lambda x: x["ep"])
        else:
            for f in sorted(s["dir"].glob("*.mkv")):
                m = re.match(r"\[(\d+)\]\.mkv$", f.name)
                if not m:
                    continue
                ep = int(m.group(1))
                items.append({"tag": s["tag"], "ep": ep, "title": titles["s3"][ep - 1],
                              "name": s["file"].replace("{ep3}", f"{ep:03d}"),
                              "src": str(f), "ass": str(s["subs"] / f"[{ep:02d}].ass")})
            items.sort(key=lambda x: x["ep"])
        if len(items) != s["episodeCount"]:
            sys.exit(f"{s['id']} 集数不符：{len(items)} != {s['episodeCount']}")
        plan["series"].append({
            "meta": {k: s[k] for k in ("id", "tag", "title", "titleRomaji", "year",
                                       "genres", "studio", "rating", "summary",
                                       "episodeCount", "file")},
            "cover": s["cover"], "season": s["season"], "items": items,
        })
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print("plan:", {s["meta"]["id"]: len(s["items"]) for s in plan["series"]})
    return plan


def load_plan():
    return json.loads(PLAN.read_text(encoding="utf-8"))


# ────────────────────────── 数据 / 封面 / 字幕 ──────────────────────────
def write_anime_js(s):
    m = s["meta"]
    data = {
        "id": m["id"], "title": m["title"], "titleRomaji": m["titleRomaji"],
        "year": m["year"], "genres": m["genres"], "status": "已完结",
        "rating": m["rating"], "studio": m["studio"], "summary": m["summary"],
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


def prepare_subs(plan):
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    idx = json.loads(SUBS_INDEX.read_text(encoding="utf-8")) if SUBS_INDEX.exists() else {}
    ok = 0
    for s in plan["series"]:
        aid = s["meta"]["id"]
        season = s["season"]
        ep_map = {}
        for it in s["items"]:
            ass = Path(it["ass"])
            if season == "s1":
                cues = ass_to_cues(ass, S1_CN_INLINE, S1_CN_SEP, S1_JP_SEP)
                label = "简日"
            elif season == "s2":
                if it["ep"] == 14:
                    cues = ass_to_cues(ass, OVA_CN_INLINE)
                    label = "简体"
                else:
                    cues = ass_to_cues(ass, S2_CN_INLINE, S2_CN_SEP, S2_JP_SEP)
                    label = "简日"
            else:
                cues = ass_to_cues(ass, S3_CN_INLINE)
                label = "简体"
            fname = it["name"][:-4] + ".vtt"
            write_vtt(cues, SUBS_DIR / fname)
            ep_map[str(it["ep"])] = [{"src": fname, "label": label, "lang": "zh"}]
            ok += 1
        idx[aid] = ep_map
        print(f"[字幕] {aid}: {len(ep_map)} 集")
    SUBS_INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"字幕完成：{ok} 个 VTT")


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


# ────────────────────────── 转码 / 重封装 ──────────────────────────
def out_path(item):
    return OUT_DIR / item["name"]


def done_path(item):
    return DONE_DIR / (item["name"] + ".ok")


def target_kbps(dur, cap):
    if dur <= 0:
        return 1500
    total = BUDGET * 8 / dur / 1000
    return max(600, int(min(cap, total - 128)))


def process_one(item):
    final = out_path(item)
    done = done_path(item)
    if done.exists() and final.exists():
        return "skip"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    DONE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = final.with_suffix(".part.mp4")
    try:
        if tmp.exists():
            tmp.unlink()
    except OSError:
        pass

    if item.get("kind") == "remux":
        return process_remux(item, tmp, final, done)

    src = item["src"]
    dur, codec, w, h, hdr = T.probe(src)
    vidx, tracks = T.probe_streams(src)
    pick = T.pick_audio(tracks)
    if dur <= 0:
        log(f"[TC-FAIL] {item['name']} 读不到时长")
        return "fail"
    vkbps = target_kbps(dur, VIDEO_KBPS)
    for attempt in range(4):
        vf = "format=yuv420p"
        hwdecs = ["hevc_cuvid", None] if codec == "hevc" else [None]
        ok = False
        r = None
        for hw in hwdecs:
            cmd = [FF, "-y", "-hide_banner", "-loglevel", "error"]
            if hw:
                cmd += ["-c:v", hw]
            cmd += ["-i", src, "-map", f"0:{vidx}"]
            cmd += ["-map", f"0:{pick['idx']}"] if pick else ["-an"]
            cmd += ["-sn", "-dn", "-map_chapters", "-1", "-vf", vf]
            cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                    "-b:v", f"{vkbps}k", "-maxrate", f"{vkbps}k", "-bufsize", f"{vkbps * 2}k",
                    "-profile:v", "high", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                    "-movflags", "+faststart", str(tmp)]
            t0 = time.time()
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                               creationflags=CNW)
            if r.returncode == 0 and tmp.exists():
                ok = True
                break
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        if not ok:
            log(f"[TC-FAIL] {item['name']} ffmpeg 失败: {r.stderr[-200:] if r else ''}")
            return "fail"
        size = tmp.stat().st_size
        od = T.probe_duration(str(tmp))
        if size > LIMIT:
            log(f"[RETRY] {item['name']} 输出 {size / 2**30:.2f}GB 超 1.85GB，降码率重试")
            vkbps = int(vkbps * 0.93)
            tmp.unlink()
            continue
        if dur and abs(od - dur) > 10:
            log(f"[RETRY] {item['name']} 时长差 {abs(od - dur):.0f}s，重试")
            tmp.unlink()
            vkbps = int(vkbps * 0.97)
            continue
        os.replace(tmp, final)
        done.write_text(json.dumps({"size": size, "vkbps": vkbps, "dur": od}), encoding="utf-8")
        log(f"[TC-OK] {item['name']} {size / 2**20:.0f}MB {vkbps}k {w}x{h} {time.time()-t0:.0f}s")
        return "ok"
    log(f"[TC-FAIL] {item['name']} 重试耗尽")
    return "fail"


def process_remux(item, tmp, final, done):
    # 源已 1080p H.264 且硬字幕：视频流原样拷贝，只把 5.1 音轨转 AAC 128k 立体声并加 faststart
    src = item["src"]
    dur, codec, w, h, hdr = T.probe(src)
    vidx, tracks = T.probe_streams(src)
    pick = T.pick_audio(tracks)
    if dur <= 0:
        log(f"[TC-FAIL] {item['name']} 读不到时长")
        return "fail"
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error",
           "-i", src, "-map", f"0:{vidx}"]
    cmd += ["-map", f"0:{pick['idx']}"] if pick else ["-an"]
    cmd += ["-sn", "-dn", "-map_chapters", "-1",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart", str(tmp)]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", creationflags=CNW)
    if r.returncode != 0 or not tmp.exists():
        log(f"[TC-FAIL] {item['name']} remux 失败: {r.stderr[-200:]}")
        return "fail"
    size = tmp.stat().st_size
    od = T.probe_duration(str(tmp))
    if size > LIMIT:
        log(f"[TC-FAIL] {item['name']} remux {size / 2**30:.2f}GB 超限")
        tmp.unlink()
        return "fail"
    if dur and abs(od - dur) > 10:
        log(f"[TC-FAIL] {item['name']} remux 时长差 {abs(od - dur):.0f}s")
        tmp.unlink()
        return "fail"
    os.replace(tmp, final)
    done.write_text(json.dumps({"size": size, "vkbps": 0, "dur": od, "kind": "copy"}), encoding="utf-8")
    log(f"[TC-OK] {item['name']} {size / 2**20:.0f}MB remux-1080p {w}x{h} {time.time()-t0:.0f}s")
    return "ok"


# ────────────────────────── 上传 ──────────────────────────
def api_retry(method, path, body=None, tries=40):
    for i in range(tries):
        try:
            st, res = RU.api(method, path, body)
            if isinstance(st, int) and st != 0:
                return st, res
        except Exception as e:
            if i % 5 == 0:
                log(f"  [API] {type(e).__name__} retry {i+1}")
        time.sleep(2.5)
    raise RuntimeError(f"GitHub API 不可达: {path}")


def list_assets(rel_id):
    out, page = [], 1
    while True:
        st, lst = api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/{rel_id}/assets?per_page=100&page={page}")
        if not isinstance(lst, list) or not lst:
            break
        out.extend(lst)
        if len(lst) < 100:
            break
        page += 1
    return out


def raw_upload(upload_path, file_path, name, max_seconds=3600):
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
            if sent % (100 << 20) < (1 << 20):
                print(f"    {sent / 2**20:.0f}/{size / 2**20:.0f} MB", flush=True)
            if time.time() - t0 > max_seconds:
                tls.close()
                raise TimeoutError(f"上传太慢 {sent/2**20:.0f}/{size/2**20:.0f}MB")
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


_state_lock = threading.Lock()


def ensure_release(tag, title, body, rel_cache):
    if tag in rel_cache:
        return rel_cache[tag]
    st, rel = api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/tags/{tag}")
    if st != 200 or not isinstance(rel, dict):
        st, rel = api_retry("POST", f"/repos/{RU.OWNER}/{RU.REPO}/releases", {
            "tag_name": tag, "name": title, "body": body,
            "draft": False, "prerelease": False,
        })
        if st >= 300:
            raise RuntimeError(f"建 Release 失败 {tag}: {st} {rel}")
        log(f"[REL] 新建 {tag} id={rel.get('id')}")
    rel_cache[tag] = rel
    return rel


def upload_one(item, title, body, state, rel_cache):
    tag, name = item["tag"], item["name"]
    key = f"{tag}/{name}"
    f = out_path(item)
    if not f.exists():
        return False
    local_size = f.stat().st_size
    if state.get(key, {}).get("size") == local_size:
        return True
    rel = ensure_release(tag, title, body, rel_cache)
    assets = list_assets(rel["id"])
    for a in assets:
        if a.get("state") != "uploaded":
            log(f"清理未完成资产 {a['name']} state={a.get('state')}")
            api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
    assets = list_assets(rel["id"])
    old = [a for a in assets if a["name"] == name]
    if old and any(a.get("size") == local_size and a.get("state") == "uploaded" for a in old):
        with _state_lock:
            state[key] = {"size": local_size}
            STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"[UP-OK] {key} 已存在同大小资产")
        return True
    for a in old:
        log(f"[DEL] {key} 旧资产 {a.get('size', 0) / 2**20:.0f}MB")
        api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
    if old:
        time.sleep(2)
    upload_path = re.sub(r"^https://[^/]+", "", rel["upload_url"].split("{")[0])
    for attempt in range(1, 8):
        try:
            code, resp = raw_upload(upload_path, str(f), name)
        except Exception as e:
            log(f"[UP-WARN] {name} {type(e).__name__}: {e} 重试 {attempt}/7")
            time.sleep(5)
            continue
        if code < 300:
            break
        log(f"[UP-WARN] {name} HTTP {code}: {resp[:120]} 重试 {attempt}/7")
        time.sleep(5)
    else:
        log(f"[UP-FAIL] {name}")
        return False
    assets = list_assets(rel["id"])
    hit = [a for a in assets if a["name"] == name and a.get("state") == "uploaded"]
    if hit and hit[0].get("size") == local_size:
        with _state_lock:
            state[key] = {"size": local_size}
            STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"[UP-OK] {tag}/{name} {local_size / 2**20:.0f}MB")
        return True
    log(f"[UP-FAIL] {name} 校验不通过 hit={[a.get('size') for a in hit]}")
    return False


# ────────────────────────── 主流程 ──────────────────────────
def run(workers=2, only_upload=False):
    plan = load_plan()
    items, meta_by_tag = [], {}
    for s in plan["series"]:
        m = s["meta"]
        meta_by_tag[m["tag"]] = (m["title"], f"{m['title']}（1080p MP4）")
        for it in s["items"]:
            items.append(it)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    rel_cache = {}
    all_tc_done = threading.Event()

    def uploader():
        while True:
            pending = [it for it in items
                       if not state.get(f"{it['tag']}/{it['name']}", {}).get("size")]
            if not pending:
                return
            did = False
            for it in pending:
                if not done_path(it).exists() or not out_path(it).exists():
                    continue
                title, body = meta_by_tag[it["tag"]]
                try:
                    upload_one(it, title, body, state, rel_cache)
                except Exception as e:
                    log(f"[UP-ERR] {it['name']} {type(e).__name__}: {e}")
                did = True
                break   # 重新扫描，保持顺序
            if not did:
                if all_tc_done.is_set():
                    left = [it["name"] for it in pending]
                    log(f"[UPLOAD-END] 仍有 {len(left)} 个未完成: {left[:10]}")
                    return
                time.sleep(10)

    if only_upload:
        all_tc_done.set()
    up_thread = threading.Thread(target=uploader, daemon=True)
    up_thread.start()
    if not only_upload:
        todo = [it for it in items if not done_path(it).exists()]
        log(f"=== 开始处理 {len(todo)}/{len(items)}，workers={workers} ===")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(process_one, it): it for it in todo}
            res = {"ok": 0, "skip": 0, "fail": 0}
            for fut in as_completed(futs):
                it = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:
                    log(f"[TC-ERR] {it['name']} {type(e).__name__}: {e}")
                    r = "fail"
                res[r] = res.get(r, 0) + 1
        log(f"=== 处理结束 ok={res.get('ok')} skip={res.get('skip')} fail={res.get('fail')} ===")
        all_tc_done.set()
    up_thread.join()
    okc = sum(1 for it in items if state.get(f"{it['tag']}/{it['name']}", {}).get("size"))
    log(f"=== 全部流程结束 已上传 {okc}/{len(items)} ===")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "prepare", "run", "upload"])
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    if a.cmd == "plan":
        build_plan()
    elif a.cmd == "prepare":
        prepare()
    elif a.cmd == "run":
        run(a.workers, False)
    else:
        run(a.workers, True)
