#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""铁甲小宝(52集) + 迪迦奥特曼(52集) 上传：
  python kabutack_tiga_batch.py plan      → 生成 _kt_plan.json
  python kabutack_tiga_batch.py prepare   → 封面、数据文件、索引
  python kabutack_tiga_batch.py run       → 转码 1080p + 边完成边上传（断点续传）
  python kabutack_tiga_batch.py upload    → 只补传已完成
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

KB_DIR = Path(r"H:/《铁甲小宝 ビーロボカブタック》 (1997)[国语配音]")
TG_DIR = Path(r"H:/迪迦奥特曼中配典藏版52集全1080P高码率48.3G")
OUT_DIR = ROOT / "_transcoded" / "kt"
DONE_DIR = OUT_DIR / "_done"
PLAN = ROOT / "_kt_plan.json"
STATE = ROOT / "_kt_state.json"
LOG = ROOT / "_kt_run.log"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
KB_TITLES = ROOT / "_kb_titles.json"      # 简体中文集标题
FF = T.FFMPEG
CNW = 0x08000000
BUDGET = int(1.80 * 1024 ** 3)
LIMIT = int(1.85 * 1024 ** 3)
VIDEO_KBPS = 3500

SERIES = [
    {
        "id": "kabutack-1997", "tag": "kabutack-1997",
        "title": "铁甲小宝", "titleRomaji": "B-Robo Kabutack", "year": 1997,
        "genres": ["特摄", "科幻", "喜剧", "冒险"],
        "studio": "东映", "rating": 8.8,
        "summary": "机器人博士高圆寺寅彦为了寻找能实现愿望的「和平星」，开发了 B 系列机器人后神秘失踪。三年后，少年高圆寺让遇到了机器人卡布达，与伙伴们一起踏上寻找和平星的旅程，并与蟑螂恶霸、鲨鱼辣椒等反派机器人展开一场场斗智斗勇的对决。",
        "episodeCount": 52, "file": "kabutack-1997-ep{ep3}.mp4",
        "cover": str(ROOT / "_kb_cover.jpg"),
    },
    {
        "id": "ultraman-tiga-1996", "tag": "ultraman-tiga-1996",
        "title": "迪迦奥特曼", "titleRomaji": "Ultraman Tiga", "year": 1996,
        "genres": ["特摄", "科幻", "动作", "冒险"],
        "studio": "圆谷制作", "rating": 9.6,
        "summary": "21 世纪初，地球和平联盟 TPC 的 GUTS 小队在调查陨石时空囊时得知大灾难将至。青年大古在危急关头化作光与金字塔中的光之巨人融合，成为迪迦奥特曼，与 GUTS 队员一同迎战接连出现的怪兽与外星人。",
        "episodeCount": 52, "file": "ultraman-tiga-1996-ep{ep3}.mp4",
        "cover": str(ROOT / "_tg_cover.jpg"),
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
    kb_titles = {int(k): v for k, v in json.loads(KB_TITLES.read_text(encoding="utf-8")).items()}

    # 铁甲小宝
    s = SERIES[0]
    items = []
    for f in sorted(KB_DIR.glob("*.mkv")):
        m = re.search(r"S01E(\d+)", f.name)
        if not m:
            continue
        ep = int(m.group(1))
        items.append({
            "tag": s["tag"], "ep": ep, "title": kb_titles.get(ep, ""),
            "name": s["file"].replace("{ep3}", f"{ep:03d}"),
            "src": str(f),
        })
    items.sort(key=lambda x: x["ep"])
    if len(items) != s["episodeCount"]:
        sys.exit(f"{s['id']} 集数不符：{len(items)}")
    plan["series"].append({
        "meta": {k: s[k] for k in ("id", "tag", "title", "titleRomaji", "year",
                                   "genres", "studio", "rating", "summary",
                                   "episodeCount", "file")},
        "cover": s["cover"], "items": items,
    })

    # 迪迦奥特曼
    s = SERIES[1]
    items = []
    for f in TG_DIR.glob("*.flv"):
        m = re.match(r"(\d+)(.+)\.flv$", f.name)
        if not m:
            continue
        ep = int(m.group(1))
        items.append({
            "tag": s["tag"], "ep": ep, "title": m.group(2).strip(),
            "name": s["file"].replace("{ep3}", f"{ep:03d}"),
            "src": str(f),
        })
    items.sort(key=lambda x: x["ep"])
    if len(items) != s["episodeCount"]:
        sys.exit(f"{s['id']} 集数不符：{len(items)}")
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


# ────────────────────────── 转码 ──────────────────────────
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
        hwdecs = []
        if codec == "hevc":
            hwdecs = ["hevc_cuvid", None]
        elif codec == "h264":
            hwdecs = ["h264_cuvid", None]
        else:
            hwdecs = [None]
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
                break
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
