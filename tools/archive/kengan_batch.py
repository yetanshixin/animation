#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""拳愿阿修罗 第一季(24集) + 第二季(28集) 上传：
  python kengan_batch.py plan      → 扫描源文件生成 _kengan_plan.json
  python kengan_batch.py prepare   → 封面、字幕转 VTT、数据文件、索引
  python kengan_batch.py run       → 第一季转码 1080p + 第二季重封装，边完成边上传（断点续传）
  python kengan_batch.py upload    → 只补传已完成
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

BASE = Path(r"H:/拳愿阿修罗")
S1_DIR = BASE / "第一季"
S2_DIRS = [BASE / "第二季" / "S02.Part1", BASE / "第二季" / "S02.Part2"]
OUT_DIR = ROOT / "_transcoded" / "kengan"
DONE_DIR = OUT_DIR / "_done"
PLAN = ROOT / "_kengan_plan.json"
STATE = ROOT / "_kengan_state.json"
LOG = ROOT / "_kengan_run.log"
SUBS_DIR = ROOT / "assets" / "subs"
SUBS_INDEX = SUBS_DIR / "index.json"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
BGM = ROOT / "_kengan_bgm.json"
FF = T.FFMPEG
CNW = 0x08000000
FLAGS = 0x08000000 | 0x00000200
BUDGET = int(1.80 * 1024 ** 3)
LIMIT = int(1.85 * 1024 ** 3)
VIDEO_KBPS = 3500

SERIES = [
    {
        "id": "kengan-ashura-s1", "tag": "kengan-ashura-s1",
        "title": "拳愿阿修罗", "titleRomaji": "Kengan Ashura", "year": 2019,
        "genres": ["格斗", "动作", "热血", "运动"],
        "studio": "Larx Entertainment", "rating": 8.8,
        "summary": "平凡上班族山下一夫在神秘斗技者十鬼蛇王马的引领下，踏入以巨额利益为赌注、由企业雇佣斗技者互相厮杀的「拳愿仕合」。从地下擂台到决定日本第一的「拳愿绝命淘汰赛」，两人在血肉横飞的战场上迎战各路强敌。",
        "episodeCount": 24, "file": "kengan-ashura-s1-ep{ep3}.mp4",
        "cover": str(ROOT / "_kengan_cover_s1.jpg"),
        "titles": {"132817": (1, 12), "289031": (13, 24)},
    },
    {
        "id": "kengan-ashura-s2", "tag": "kengan-ashura-s2",
        "title": "拳愿阿修罗 第二季", "titleRomaji": "Kengan Ashura Season 2", "year": 2023,
        "genres": ["格斗", "动作", "热血", "运动"],
        "studio": "Larx Entertainment", "rating": 8.6,
        "summary": "「拳愿绝命淘汰赛」进入白热化阶段，十鬼蛇王马与山下一夫接连迎战来自各大企业的顶尖斗技者。面对吴之一族、乃木集团等强敌的挑战，两人朝着日本第一的宝座一路奋战到底。",
        "episodeCount": 28, "file": "kengan-ashura-s2-ep{ep3}.mp4",
        "cover": str(ROOT / "_kengan_cover_s2.jpg"),
        "titles": {"375512": (1, 12), "455677": (13, 28)},
    },
]


# ────────────────────────── 集标题 ──────────────────────────
def load_titles(mapping):
    data = json.loads(BGM.read_text(encoding="utf-8"))
    try:
        from opencc import OpenCC
        cc = OpenCC("t2s")
        conv = cc.convert
    except Exception:
        conv = lambda s: s
    out = {}
    for sid, (lo, hi) in mapping.items():
        eps = data[sid]["episodes"]
        eps = sorted(eps, key=lambda x: x[0])
        for idx, (num, title) in enumerate(eps):
            ep = lo + idx
            if ep > hi:
                break
            out[ep] = conv(title.strip())
    return out


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ────────────────────────── plan ──────────────────────────
def build_plan():
    plan = {"series": []}

    # 第一季：24 个 HEVC MKV
    s1 = SERIES[0]
    t1 = load_titles(s1["titles"])
    s1_items = []
    for f in sorted(S1_DIR.glob("*.mkv")):
        m = re.search(r"\[(\d{2})\]", f.name)
        if not m:
            continue
        ep = int(m.group(1))
        s1_items.append({
            "tag": s1["tag"], "ep": ep, "title": t1.get(ep, ""),
            "name": s1["file"].replace("{ep3}", f"{ep:03d}"),
            "src": str(f), "kind": "transcode",
        })
    s1_items.sort(key=lambda x: x["ep"])
    if len(s1_items) != s1["episodeCount"]:
        sys.exit(f"第一季集数不符：{len(s1_items)} != {s1['episodeCount']}")

    # 第二季：28 个硬字幕 MP4
    s2 = SERIES[1]
    t2 = load_titles(s2["titles"])
    s2_map = {}
    for d in S2_DIRS:
        for f in sorted(d.glob("*.mp4")):
            m = re.search(r"S02E(\d+)", f.name, re.I)
            if not m:
                continue
            ep = int(m.group(1))
            s2_map[ep] = f
    s2_items = []
    for ep in sorted(s2_map):
        s2_items.append({
            "tag": s2["tag"], "ep": ep, "title": t2.get(ep, ""),
            "name": s2["file"].replace("{ep3}", f"{ep:03d}"),
            "src": str(s2_map[ep]), "kind": "remux",
        })
    if len(s2_items) != s2["episodeCount"]:
        sys.exit(f"第二季集数不符：{len(s2_items)} != {s2['episodeCount']}")

    for s, items in ((s1, s1_items), (s2, s2_items)):
        plan["series"].append({
            "meta": {k: s[k] for k in ("id", "tag", "title", "titleRomaji", "year",
                                       "genres", "studio", "rating", "summary",
                                       "episodeCount", "file")},
            "cover": s["cover"],
            "items": items,
        })

    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"plan: {len(s1_items) + len(s2_items)} 个视频（S1={len(s1_items)} S2={len(s2_items)}）")
    return plan


def load_plan():
    return json.loads(PLAN.read_text(encoding="utf-8"))


# ────────────────────────── 字幕（第一季 ASS → VTT） ──────────────────────────
CN_STYLES = {"TEXT CN", "TEXT CN UP", "OP CN", "ED CN"}
JP_STYLES = {"TEXT JP", "TEXT JP UP", "OP JP", "ED JP"}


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


def ass_to_cues(path):
    txt = path.read_text(encoding="utf-8-sig", errors="replace")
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
        if style in CN_STYLES or style in JP_STYLES:
            key = (round(st, 2), round(en, 2))
            slot = sep.setdefault(key, {"cn": [], "jp": [], "t": (st, en)})
            text = ass_plain(p[9])
            if not text:
                continue
            lines = [x.strip() for x in text.split("\n") if x.strip()]
            (slot["cn"] if style in CN_STYLES else slot["jp"]).extend(lines)
    cues = []
    for (_, _), slot in sep.items():
        lines, seen = [], set()
        for x in slot["cn"] + slot["jp"]:
            if x in seen:
                continue
            seen.add(x)
            lines.append(x)
        if lines:
            cues.append((slot["t"][0], slot["t"][1], "\n".join(lines)))
    cues.sort(key=lambda c: (c[0], c[1]))
    return cues


def write_vtt(cues, dst):
    parts = ["WEBVTT\n"]
    for st, en, text in cues:
        parts.append(f"{vtt_time(st)} --> {vtt_time(en)}\n{text}\n")
    dst.write_text("\n".join(parts) + "\n", encoding="utf-8")


def prepare_subs(plan):
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    idx = json.loads(SUBS_INDEX.read_text(encoding="utf-8")) if SUBS_INDEX.exists() else {}
    s1 = plan["series"][0]
    ep_map = {}
    for it in s1["items"]:
        ass = Path(it["src"][:-4] + ".JPSC.ass")
        if not ass.exists():
            print(f"[FAIL] 找不到字幕 {ass.name}")
            continue
        cues = ass_to_cues(ass)
        fname = it["name"][:-4] + ".vtt"
        write_vtt(cues, SUBS_DIR / fname)
        ep_map[str(it["ep"])] = [{"src": fname, "label": "简日", "lang": "zh"}]
    idx[s1["meta"]["id"]] = ep_map
    SUBS_INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[字幕] {s1['meta']['id']}: {len(ep_map)} 集")
    # 第二季为硬字幕，不登记字幕轨
    if s1["meta"]["id"] in idx:
        pass


# ────────────────────────── 数据 / 封面 ──────────────────────────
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

    if item["kind"] == "remux":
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
