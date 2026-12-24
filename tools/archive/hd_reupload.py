#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 142 个旧 720p/低码率资源重转最高清并替换上传：
  python hd_reupload.py plan     → 生成 _hd_plan.json
  python hd_reupload.py run      → 转码(2 并发) + 边完成边替换上传（可重复续跑）
  python hd_reupload.py upload   → 只跑上传（补传已完成）
规范：单文件总预算 1.80GiB（GitHub 单文件上限 2GB，留安全余量），源最高分辨率保留，码率尽量打满。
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
import transcode as TG             # noqa: E402

FF = T.FFMPEG
CNW = 0x08000000
PLAN = ROOT / "_hd_plan.json"
OUT_DIR = ROOT / "_transcoded" / "hd"
DONE_DIR = OUT_DIR / "_done"
STATE = ROOT / "_hd_state.json"
LOG = ROOT / "_hd_run.log"
BUDGET = int(1.80 * 1024 ** 3)
LIMIT = int(1.85 * 1024 ** 3)
HDR_VF = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
          "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def build_plan():
    items = []

    def add(tag, name, **kw):
        d = {"tag": tag, "name": name, "kind": "av", "max_h": None, "vcap": 3500,
             "src": "", "audio_src": "", "label": name}
        d.update(kw)
        items.append(d)

    # ── Arcane S1/S2（4K HDR 源，2160p 方案） ──
    s1_dir = Path(r"H:/双城之战/第一季/[UHD.BluRay][2160p][x265][国英双音轨][简繁内封字幕]")
    s2_dir = Path(r"H:/双城之战/第二季/[4K][超分][2160p][简繁内封字幕]")
    def ep_of(p):
        m = re.search(r"S0\dE(\d+)", p.name, re.I) or re.search(r"\[(\d{2})\]", p.name)
        return int(m.group(1)) if m else 0
    for ep, p in sorted(((ep_of(p), p) for p in s1_dir.glob("*.mkv"))):
        if ep:
            add("arcane-s1", f"arcane-s1-ep{ep:03d}.mp4", src=str(p), vcap=5000)
    for ep, p in sorted(((ep_of(p), p) for p in s2_dir.glob("*.mkv"))):
        if ep:
            add("arcane-s2", f"arcane-s2-ep{ep:03d}.mp4", src=str(p), vcap=5000)

    # ── Ghibli 30 部 ──
    gdirs = {}
    for d in TG.SRC_ROOT.iterdir():
        if d.is_dir():
            meta = TG.pick_meta(d.name)
            mkv = TG.find_mkv(d)
            if meta and mkv:
                gdirs[meta[0]] = str(mkv)
    gdirs["aya-and-the-witch-2021"] = str(next(Path(r"H:/阿雅与魔女 蓝光 REMUX").glob("*.mkv")))
    gdirs["the-boy-and-the-heron-2023"] = str(next(Path(r"H:/你想活出怎样的人生").glob("*.mkv")))
    import glob
    for f in sorted(glob.glob(str(ROOT / "data" / "animes" / "*.js"))):
        if f.endswith("index.js"):
            continue
        txt = open(f, encoding="utf-8").read()
        if '"tag": "ghibli"' not in txt:
            continue
        slug = os.path.basename(f)[:-3]
        m = re.search(r'"file":\s*"([^"]+)"', txt)
        name = m.group(1).replace("{ep3}", "001") if m else f"{slug}.mp4"
        src = gdirs.get(slug)
        if not src:
            raise SystemExit(f"找不到吉卜力源: {slug}")
        add("ghibli", name, src=src, vcap=3500,
            max_h=(1080 if slug == "the-boy-and-the-heron-2023" else None),
            label=slug)

    # ── Disney 94 部（排除 mickeys-once-upon-a-christmas-1999） ──
    dplan = json.load(open(ROOT / "_disney_plan.json", encoding="utf-8"))
    low = {"mickeys-once-upon-a-christmas-1999"}
    for x in dplan:
        if x["action"] != "transcode" or x["id"] in low:
            continue
        name = f'{x["id"]}.mp4'
        if x["id"] == "robin-hood-1973":
            vdir = Path(x["path"]).parent
            v1080 = str(next(vdir.glob("*1080p*RARBG.mp4")))
            add("disney", name, kind="robin", src=v1080, audio_src=x["path"], label=x["id"])
            continue
        src = x["path"]
        if not os.path.exists(src):
            if x["id"] == "maleficent-2014":
                cand = [y for y in glob.glob("H:/迪士尼/**/沉睡魔咒*/*.mp4", recursive=True)
                        if os.path.getsize(y) > 3 * 10 ** 9]
                if cand:
                    src = cand[0]
        if not os.path.exists(src):
            raise SystemExit(f"迪士尼源不存在: {x['id']} {src}")
        add("disney", name, src=src, vcap=3500, max_h=1080, label=x["id"])
    toy = next(Path(r"H:/迪士尼/迪士尼动画电影合集珍藏版03").glob(
        "玩具总动员：遗忘的时光.Toy Story.That.Time.Forgot.2014*"))
    add("disney", "toy-story-that-time-forgot-2014.mp4",
        src=str(next(toy.glob("*.mkv"))), vcap=3500, max_h=1080,
        label="toy-story-that-time-forgot-2014")

    PLAN.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print("plan:", len(items), Counter(x["tag"] for x in items))
    return items


def load_plan():
    return json.loads(PLAN.read_text(encoding="utf-8"))


def target_kbps(dur, cap):
    if dur <= 0:
        return 1500
    total = BUDGET * 8 / dur / 1000
    return max(600, int(min(cap, total - 128)))


# ────────────────────────── 转码 ──────────────────────────
def out_path(item):
    return OUT_DIR / item["name"]


def done_path(item):
    return DONE_DIR / (item["name"] + ".ok")


def probe_file(p):
    return T.probe(str(p))


def transcode_one(item):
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

    if item["kind"] == "robin":
        return transcode_robin(item, tmp, final, done)

    src = item["src"]
    dur, codec, w, h, hdr = probe_file(src)
    vidx, tracks = T.probe_streams(src)
    pick = T.pick_audio(tracks)
    if dur <= 0:
        log(f"[TC-FAIL] {item['name']} 读不到时长")
        return "fail"
    vkbps = target_kbps(dur, item["vcap"])
    for attempt in range(4):
        scale = ""
        if item["max_h"] and h > item["max_h"]:
            scale = f"scale=-2:{item['max_h']},"
        vf = scale + (HDR_VF if hdr else "format=yuv420p")
        hwdecs = ["hevc_cuvid", None] if codec == "hevc" else [None]
        ok = False
        for hw in hwdecs:
            cmd = [FF, "-y", "-hide_banner", "-loglevel", "error"]
            if hw:
                cmd += ["-c:v", hw]
            cmd += ["-i", src, "-map", f"0:{vidx}"]
            cmd += ["-map", f"0:{pick['idx']}"] if pick else ["-an"]
            cmd += ["-sn", "-dn", "-map_chapters", "-1", "-vf", vf]
            if hdr:
                cmd += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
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
            log(f"[TC-FAIL] {item['name']} ffmpeg 失败: {r.stderr[-200:]}")
            return "fail"
        size = tmp.stat().st_size
        od = T.probe_duration(str(tmp))
        if size > LIMIT:
            log(f"[RETRY] {item['name']} 输出 {size / 2**30:.2f}GB 超 1.85GB，降低码率重试")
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
        log(f"[TC-OK] {item['name']} {size / 2**20:.0f}MB {vkbps}k {w}x{h}→{hdr and 'HDR' or 'SDR'} {time.time()-t0:.0f}s")
        return "ok"
    log(f"[TC-FAIL] {item['name']} 重试耗尽")
    return "fail"


def transcode_robin(item, tmp, final, done):
    # 1080p 视频流直接复制 + CMCT 国语轨转 AAC
    _, tracks = T.probe_streams(item["audio_src"])
    pick = next((t for t in tracks if "国语" in (t.get("title") or "") or t["lang"] in ("chi", "zho")), tracks[-1])
    dur, _, _, _, _ = probe_file(item["src"])
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error",
           "-i", item["src"], "-i", item["audio_src"],
           "-map", "0:v:0", "-map", f"1:{pick['idx']}",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ac", "2",
           "-sn", "-dn", "-map_chapters", "-1", "-movflags", "+faststart", str(tmp)]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", creationflags=CNW)
    if r.returncode != 0 or not tmp.exists():
        log(f"[TC-FAIL] {item['name']} remux 失败: {r.stderr[-200:]}")
        return "fail"
    size = tmp.stat().st_size
    if size > LIMIT:
        log(f"[TC-FAIL] {item['name']} remux {size / 2**30:.2f}GB 超限")
        tmp.unlink()
        return "fail"
    os.replace(tmp, final)
    done.write_text(json.dumps({"size": size, "vkbps": 0, "dur": dur, "kind": "copy"}), encoding="utf-8")
    log(f"[TC-OK] {item['name']} {size / 2**20:.0f}MB remux-1080p {time.time()-t0:.0f}s")
    return "ok"


# ────────────────────────── 上传替换 ──────────────────────────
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


_upload_lock = threading.Lock()


def replace_asset(item, state, rel_cache):
    tag, name = item["tag"], item["name"]
    key = f"{tag}/{name}"
    f = out_path(item)
    if not f.exists():
        return False
    local_size = f.stat().st_size
    if state.get(key, {}).get("size") == local_size:
        return True
    if tag not in rel_cache:
        st, rel = api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/tags/{tag}")
        if st != 200 or not isinstance(rel, dict):
            raise RuntimeError(f"release {tag} 不存在: {st}")
        rel_cache[tag] = rel
    rel = rel_cache[tag]
    assets = list_assets(rel["id"])
    old = [a for a in assets if a["name"] == name]
    if old and any(a.get("size") == local_size and a.get("state") == "uploaded" for a in old):
        state[key] = {"size": local_size}
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return True
    for a in old:
        log(f"[DEL] {tag}/{name} 旧资产 {a.get('size',0)/2**20:.0f}MB")
        st, res = api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
        if st >= 300:
            log(f"  [WARN] 删除 {a['id']} -> {st} {res}")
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
        state[key] = {"size": local_size}
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log(f"[UP-OK] {tag}/{name} {local_size/2**20:.0f}MB")
        return True
    log(f"[UP-FAIL] {name} 校验不通过 hit={[(a.get('size')) for a in hit]}")
    return False


# ────────────────────────── 主流程 ──────────────────────────
def run(workers=2, only_upload=False):
    items = load_plan()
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
                with _upload_lock:
                    try:
                        replace_asset(it, state, rel_cache)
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
        log(f"=== 开始转码 {len(todo)}/{len(items)}，workers={workers} ===")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(transcode_one, it): it for it in todo}
            res = {"ok": 0, "skip": 0, "fail": 0}
            for fut in as_completed(futs):
                it = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:
                    log(f"[TC-ERR] {it['name']} {type(e).__name__}: {e}")
                    r = "fail"
                res[r] = res.get(r, 0) + 1
        log(f"=== 转码结束 ok={res.get('ok')} skip={res.get('skip')} fail={res.get('fail')} ===")
        all_tc_done.set()
    up_thread.join()
    okc = sum(1 for it in items if state.get(f"{it['tag']}/{it['name']}", {}).get("size"))
    log(f"=== 全部流程结束 已上传 {okc}/{len(items)} ===")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "run", "upload"])
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    if a.cmd == "plan":
        build_plan()
    elif a.cmd == "run":
        run(a.workers, False)
    else:
        run(a.workers, True)
