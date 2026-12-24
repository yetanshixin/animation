#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""少年骇客（Ben 10 2005）第1-4季 + 剧场版 Omnitrix的奥秘 上传：
  python ben10_batch.py plan      → 扫描源文件生成 _b10_plan.json
  python ben10_batch.py prepare   → 封面、数据文件、索引
  python ben10_batch.py run       → 重封装（视频直拷 + 音频AAC）+ 边完成边上传（断点续传）
  python ben10_batch.py upload    → 只补传已完成
"""
import argparse
import json
import os
import re
import socket
import ssl
import struct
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

SRC_DIR = Path(r"D:/download/Ben 10")
OUT_DIR = ROOT / "_transcoded" / "ben10"
DONE_DIR = OUT_DIR / "_done"
PLAN = ROOT / "_b10_plan.json"
STATE = ROOT / "_b10_state.json"
LOG = ROOT / "_b10_run.log"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
TITLES = ROOT / "_b10_titles_final.json"
FF = T.FFMPEG
CNW = 0x08000000
BUDGET = int(1.80 * 1024 ** 3)
LIMIT = int(1.85 * 1024 ** 3)
VIDEO_KBPS = 3500
STUDIO = "Cartoon Network Studios"

SERIES = [
    {
        "id": "ben-10-s1", "tag": "ben-10-s1",
        "title": "少年骇客 第一季", "titleRomaji": "Ben 10 Season 1", "year": 2005,
        "genres": ["动作", "科幻", "冒险", "动画"], "studio": STUDIO, "rating": 9.4,
        "summary": "十岁男孩田小班在暑假旅行中偶然得到了外星装置 Omnitrix，从此可以变身成各种外星英雄。在爷爷马克与堂妹小玟的陪伴下，小班一边穿越美国旅行，一边与想要夺取 Omnitrix 的邪恶势力战斗，肩负起保卫世界的责任。",
        "episodeCount": 13, "file": "ben-10-s1-ep{ep3}.mp4",
        "cover": str(ROOT / "_b10_s1_cover.jpg"), "dir": "少年骇客 第1季", "season": "1",
    },
    {
        "id": "ben-10-s2", "tag": "ben-10-s2",
        "title": "少年骇客 第二季", "titleRomaji": "Ben 10 Season 2", "year": 2006,
        "genres": ["动作", "科幻", "冒险", "动画"], "studio": STUDIO, "rating": 9.5,
        "summary": "田小班、小玟和马克爷爷继续驾驶房车旅行并对抗威胁地球的敌人。随着小班掌握更多外星形态，他们会遇到永恒武士、阿尼莫博士以及来自外星的强大对手；在一次次冒险中，小班也逐渐学会为使用 Omnitrix 的力量负责。",
        "episodeCount": 13, "file": "ben-10-s2-ep{ep3}.mp4",
        "cover": str(ROOT / "_b10_s2_cover.jpg"), "dir": "少年骇客 第2季", "season": "2",
    },
    {
        "id": "ben-10-s3", "tag": "ben-10-s3",
        "title": "少年骇客 第三季", "titleRomaji": "Ben 10 Season 3", "year": 2006,
        "genres": ["动作", "科幻", "冒险", "动画"], "studio": STUDIO, "rating": 9.5,
        "summary": "田小班、小玟和马克爷爷继续旅行并保护地球。小班在使用 Omnitrix 对抗永恒武士、阿尼莫博士和其他外星敌人的过程中，发现新的变身形态，也逐渐面对与 Omnitrix 有关的危险。",
        "episodeCount": 13, "file": "ben-10-s3-ep{ep3}.mp4",
        "cover": str(ROOT / "_b10_s3_cover.jpg"), "dir": "少年骇客 第3季", "season": "3",
    },
    {
        "id": "ben-10-s4", "tag": "ben-10-s4",
        "title": "少年骇客 第四季", "titleRomaji": "Ben 10 Season 4", "year": 2007,
        "genres": ["动作", "科幻", "冒险", "动画"], "studio": STUDIO, "rating": 9.4,
        "summary": "暑假即将结束，田小班、小玟和马克爷爷仍在旅途中对抗新的威胁。小班面对永恒武士、阿尼莫博士等敌人，并在 Omnitrix 的秘密逐渐揭开、地球遭遇重大危机时承担起保护家人和世界的责任。",
        "episodeCount": 10, "file": "ben-10-s4-ep{ep3}.mp4",
        "cover": str(ROOT / "_b10_s4_cover.jpg"), "dir": "少年骇客 第4季", "season": "4",
    },
    {
        "id": "ben-10-secret-of-the-omnitrix-2007", "tag": "ben-10-secret-of-the-omnitrix-2007",
        "title": "少年骇客：Omnitrix的奥秘", "titleRomaji": "Ben 10: Secret of the Omnitrix", "year": 2007,
        "genres": ["动作", "科幻", "冒险", "动画"], "studio": STUDIO, "rating": 8.8,
        "summary": "就在田小班与董悟博士战斗之时，一道不明光线启动了 Omnitrix 的自毁模式。钻金刚在收到信号后赶来与小班汇合，一行人前往外太空寻找 Omnitrix 的发明者，以阻止自毁模式继续运行、危害宇宙安全。",
        "episodeCount": 1, "file": "ben-10-secret-of-the-omnitrix-2007.mp4",
        "cover": str(ROOT / "_b10_mv_cover.jpg"), "movie": "少年骇客：Omnitrix的奥秘.mp4", "title1": "Omnitrix的奥秘",
    },
]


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
    titles = json.loads(TITLES.read_text(encoding="utf-8"))
    for s in SERIES:
        items = []
        if "dir" in s:
            d = SRC_DIR / s["dir"]
            arr = titles[s["season"]]
            for f in sorted(d.glob("*.mp4")):
                m = re.search(r"第(\d+)话\.mp4$", f.name)
                if not m:
                    continue
                ep = int(m.group(1))
                items.append({
                    "tag": s["tag"], "ep": ep, "title": arr[ep - 1],
                    "name": s["file"].replace("{ep3}", f"{ep:03d}"),
                    "src": str(f), "kind": "annexb",
                })
            items.sort(key=lambda x: x["ep"])
        else:
            items.append({
                "tag": s["tag"], "ep": 1, "title": s["title1"],
                "name": s["file"], "src": str(SRC_DIR / s["movie"]), "kind": "annexb",
            })
        if len(items) != s["episodeCount"]:
            sys.exit(f"{s['id']} 集数不符：{len(items)} != {s['episodeCount']}")
        plan["series"].append({
            "meta": {k: s[k] for k in ("id", "tag", "title", "titleRomaji", "year",
                                       "genres", "studio", "rating", "summary",
                                       "episodeCount", "file")},
            "cover": s["cover"], "items": items,
        })
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print("plan:", {s["meta"]["id"]: len(s["items"]) for s in plan["series"]})
    return plan


def load_plan():
    return json.loads(PLAN.read_text(encoding="utf-8"))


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
    if item.get("kind") == "annexb":
        return process_annexb(item, tmp, final, done)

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


def _mp4_boxes(data, start, end):
    out, p = [], start
    while p + 8 <= end:
        size, typ = struct.unpack(">I4s", data[p:p + 8]); hdr = 8
        if size == 1:
            size = struct.unpack(">Q", data[p + 8:p + 16])[0]; hdr = 16
        elif size == 0:
            size = end - p
        if size < hdr:
            break
        out.append((typ, p, p + size, hdr))
        p += size
    return out


def _mp4_child(data, box, name):
    for c in _mp4_boxes(data, box[1] + box[3], box[2]):
        if c[0] == name:
            return c
    return None


def extract_video_annexb(src, dst):
    """这类 mp4 的 avcC 里没有 SPS/PPS，样本本身是 Annex-B（00 00 00 01 起始码）。
    按样本表把视频轨拼成裸 h264 流，供 ffmpeg -f h264 读取。"""
    import struct
    data = Path(src).read_bytes()
    top = _mp4_boxes(data, 0, len(data))
    moov = next((b for b in top if b[0] == b"moov"), None)
    if not moov:
        raise RuntimeError("no moov")
    vt = None
    for t in _mp4_boxes(data, moov[1] + moov[3], moov[2]):
        if t[0] != b"trak":
            continue
        mdia = _mp4_child(data, t, b"mdia")
        hdlr = _mp4_child(data, mdia, b"hdlr")
        if data[hdlr[1] + hdlr[3] + 8:hdlr[1] + hdlr[3] + 12] == b"vide":
            vt = t
    mdia = _mp4_child(data, vt, b"mdia")
    minf = _mp4_child(data, mdia, b"minf")
    stbl = _mp4_child(data, minf, b"stbl")
    kids = _mp4_boxes(data, stbl[1] + stbl[3], stbl[2])
    def payload(b):
        return data[b[1] + b[3]:b[2]]
    stsz = next(k for k in kids if k[0] == b"stsz"); buf = payload(stsz)
    ss, cnt = struct.unpack(">II", buf[4:12])
    sizes = list(struct.unpack(">" + "I" * cnt, buf[12:12 + 4 * cnt])) if ss == 0 else [ss] * cnt
    stco = next(k for k in kids if k[0] == b"stco"); buf = payload(stco)
    n = struct.unpack(">I", buf[4:8])[0]
    offs = list(struct.unpack(">" + "I" * n, buf[8:8 + 4 * n]))
    stsc = next(k for k in kids if k[0] == b"stsc"); buf = payload(stsc)
    n2 = struct.unpack(">I", buf[4:8])[0]
    sc = [struct.unpack(">III", buf[8 + i * 12:20 + i * 12]) for i in range(n2)]
    out = bytearray()
    sp = 0
    for ci in range(n):
        spc = sc[0][1]
        for fc, s, _d in sc:
            if fc <= ci + 1: spc = s
            else: break
        pos = offs[ci]
        for _ in range(spc):
            out += data[pos:pos + sizes[sp]]
            pos += sizes[sp]; sp += 1
    Path(dst).write_bytes(bytes(out))
    return sp, len(out)


def process_annexb(item, tmp, final, done):
    """源 mp4 的 h264 样本是 Annex-B 封装（avcC 缺 SPS/PPS）→ 抽裸流重编码 1080p H.264 3500k。"""
    src = item["src"]
    dur, codec, w, h, hdr = T.probe(src)
    if dur <= 0:
        log(f"[TC-FAIL] {item['name']} 读不到时长")
        return "fail"
    raw = OUT_DIR / (final.stem + ".h264")
    try:
        nframes, nbytes = extract_video_annexb(src, raw)
        log(f"[EXTRACT] {item['name']} {nframes} 帧 {nbytes / 2**20:.0f}MB")
    except Exception as e:
        log(f"[TC-FAIL] {item['name']} 抽流失败: {e}")
        return "fail"
    vkbps = target_kbps(dur, VIDEO_KBPS)
    try:
        for attempt in range(4):
            cmd = [FF, "-y", "-hide_banner", "-loglevel", "error",
                   "-framerate", "25", "-f", "h264", "-i", str(raw),
                   "-i", src, "-map", "0:v:0", "-map", "1:a:0",
                   "-sn", "-dn", "-map_chapters", "-1",
                   "-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                   "-b:v", f"{vkbps}k", "-maxrate", f"{vkbps}k", "-bufsize", f"{vkbps * 2}k",
                   "-profile:v", "high", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                   "-movflags", "+faststart", str(tmp)]
            t0 = time.time()
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", creationflags=CNW)
            if r.returncode != 0 or not tmp.exists():
                log(f"[TC-FAIL] {item['name']} ffmpeg 失败: {r.stderr[-200:]}")
                return "fail"
            size = tmp.stat().st_size
            od = T.probe_duration(str(tmp))
            if size > LIMIT:
                log(f"[RETRY] {item['name']} 输出 {size / 2**30:.2f}GB 超 1.85GB，降码率重试")
                vkbps = int(vkbps * 0.93); tmp.unlink(); continue
            if dur and abs(od - dur) > 10:
                log(f"[RETRY] {item['name']} 时长差 {abs(od - dur):.0f}s，重试")
                tmp.unlink(); continue
            os.replace(tmp, final)
            done.write_text(json.dumps({"size": size, "vkbps": vkbps, "dur": od}), encoding="utf-8")
            log(f"[TC-OK] {item['name']} {size / 2**20:.0f}MB {vkbps}k {w}x{h} {time.time()-t0:.0f}s")
            return "ok"
        log(f"[TC-FAIL] {item['name']} 重试耗尽")
        return "fail"
    finally:
        try: raw.unlink()
        except OSError: pass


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
