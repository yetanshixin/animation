#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""迪士尼合集批处理：
  python disney_batch.py plan      → 生成 _disney_plan.json（id/标题/动作/封面）
  python disney_batch.py prepare   → 生成 data/animes/*.js、封面、字幕、更新 index
  python disney_batch.py transcode → 转码到 _transcoded/disney/<id>.mp4（copy 项不复制）
  python disney_batch.py upload    → 上传就绪文件到 Release tag=disney（可重复执行续传）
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
from add_anime import make_cover   # noqa: E402

TAG = "disney"
CREATE_NO_WINDOW = 0x08000000   # 子进程不弹黑框
OUT_DIR = ROOT / "_transcoded" / "disney"
PLAN = ROOT / "_disney_plan.json"
SUBS_DIR = ROOT / "assets" / "subs"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"
SUBS_INDEX = SUBS_DIR / "index.json"
FF = T.FFMPEG
MAX_BYTES = int(1.85 * 1024 ** 3)

# 修正解析异常 / 繁体转简体
FIX = {
    ("熊的传说", ""):       ("熊的传说", "Brother Bear", 2003),
    ("猫儿历险记", ""):     ("猫儿历险记", "The Aristocats", 1970),
    ("爱丽丝梦游仙境2", ""): ("爱丽丝梦游仙境2", "Alice Through the Looking Glass", 2016),
    ("睡美人 Sleeping Beauty (1959)", "1959"): ("睡美人", "Sleeping Beauty", 1959),
    ("Monsters", "2013"):   ("怪兽大学", "Monsters University", 2013),
    ("Tinker", "2014"):     ("小叮当与海盗仙子", "Tinker Bell and the Pirate Fairy", 2014),
    ("驯龙高手3.特效中英字幕", "2019"): ("驯龙高手3", "How to Train Your Dragon: The Hidden World", 2019),
    ("花木蘭2", "2004"):     ("花木兰2", "Mulan II", 2004),
    ("花木蘭", "1998"):      ("花木兰", "Mulan", 1998),
    ("仙履奇緣", "1950"):    ("仙履奇缘", "Cinderella", 1950),
    ("仙履奇緣3：時間魔法", "2007"): ("仙履奇缘3：时间魔法", "Cinderella III: A Twist in Time", 2007),
    ("獅子王", "1994"):      ("狮子王", "The Lion King", 1994),
    ("獅子王2：辛巴的榮耀", "1998"): ("狮子王2：辛巴的荣耀", "The Lion King II: Simba's Pride", 1998),
    ("獅子王3", "2004"):     ("狮子王3", "The Lion King III: Hakuna Matata", 2004),
    ("海洋奇緣", "2016"):    ("海洋奇缘", "Moana", 2016),
    ("海底总动員2：多莉去哪儿", "2016"): ("海底总动员2：多莉去哪儿", "Finding Dory", 2016),
    ("小熊維尼", "2011"):    ("小熊维尼", "Winnie the Pooh", 2011),
    ("幻想曲", "2000"):      ("幻想曲2000", "Fantasia 2000", 2000),
}


def slugify(en, yr):
    s = en.lower().replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    s = re.sub(r"-+", "-", s)
    if not s.endswith(str(yr)):
        s = f"{s}-{yr}"
    return s


def pick_cover_img(d):
    imgs = [f for f in os.listdir(d) if f.lower().endswith((".jpg", ".jpeg", ".png"))]
    imgs = [f for f in imgs if "字幕" not in f]

    def rank(f):
        low = f.lower()
        is_cover = "cover" in low
        is_shot = bool(re.fullmatch(r"\d+\.(jpg|jpeg|png)", low))
        return (0 if is_cover else 1, 1 if is_shot else 0, -os.path.getsize(os.path.join(d, f)))
    return os.path.join(d, sorted(imgs, key=rank)[0]) if imgs else ""


def load_plan():
    return json.loads(PLAN.read_text(encoding="utf-8"))


def build_plan():
    keep = json.loads((ROOT / "_disney_keep.json").read_text(encoding="utf-8"))["keep"]
    plan, seen = [], {}
    for r in keep:
        key = (r["zh"], r["yr"])
        zh, en, yr = FIX.get(key, (r["zh"], r["en"], int(r["yr"]) if str(r["yr"]).isdigit() else 0))
        en, yr = en.strip(), int(yr)
        slug = slugify(en, yr)
        if slug in seen:
            sys.exit(f"[错误] slug 重复: {slug}  {seen[slug]} vs {r['path']}")
        seen[slug] = r["path"]
        d = os.path.dirname(r["path"])
        plan.append({
            "id": slug, "title": zh, "titleEn": en, "year": yr,
            "path": r["path"], "size": r["gb"],
            "action": "copy" if r["copy"] else "transcode",
            "zh_audio": r["zh_audio"],
            "cover_src": pick_cover_img(d),
        })
    plan.sort(key=lambda x: (x["year"], x["id"]))
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"共 {len(plan)} 部；copy={sum(1 for x in plan if x['action']=='copy')} "
          f"transcode={sum(1 for x in plan if x['action']=='transcode')}")
    print(f"有现成封面 {sum(1 for x in plan if x['cover_src'])}，需截帧 {sum(1 for x in plan if not x['cover_src'])}")


# ────────────────────────── 字幕 ──────────────────────────
TRAD_CHARS = "這個們說為來時會發現實體愛長門馬鳥魚鳳龍與學國過還進遠點麼樣種問題動開關間書畫歡樂夢華語兒頭無兩東車風飛魚寶島"
SIMP_CHARS = "这个们说为来时会发现实体爱长门马鸟鱼凤龙与学国过还进远点么样种问题动开关间书画欢乐梦华语儿头无两东车风飞鱼宝岛"


def decode_text(path):
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def detect_lang(text):
    cjk = sum(1 for ch in text if "一" <= ch <= "鿿")
    if cjk < 50:
        return "eng"
    trad = sum(text.count(c) for c in TRAD_CHARS)
    simp = sum(text.count(c) for c in SIMP_CHARS)
    return "cht" if trad > simp else "chs"


def classify_sub(path):
    """返回 (kind, bilingual, ext)  kind ∈ chs/cht/eng"""
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    tok = os.path.splitext(name)[0].split(".")[-1].lower().replace("&amp;", "&")
    has_chs = ("chs" in tok) or ("简" in tok)
    has_cht = ("cht" in tok) or ("繁" in tok)
    has_eng = ("eng" in tok) or ("英文" in tok) or ("&en" in tok) or (tok == "en")
    if has_chs and not has_cht:
        return "chs", has_eng, ext
    if has_cht and not has_chs:
        return "cht", has_eng, ext
    if not has_chs and not has_cht and has_eng:
        return "eng", False, ext
    # 无明确标记（如 token=AAC-RARBG / zh / chi / ch）→ 读内容判断
    lang = detect_lang(decode_text(path))
    return lang, False, ext


def pick_subs(d):
    files = sorted(os.path.join(d, f) for f in os.listdir(d)
                   if f.lower().endswith((".srt", ".ass", ".ssa")))
    if not files:
        return []
    chs, cht, eng = [], [], []
    for p in files:
        kind, bi, ext = classify_sub(p)
        rec = (bi, ext != ".srt", p)   # 优先纯中文、优先 srt
        {"chs": chs, "cht": cht, "eng": eng}[kind].append(rec)
    out = []
    if chs:
        bi, _, p = min(chs)
        out.append({"path": p, "kind": "chs", "label": "简英" if bi else "简体", "lang": "zh"})
    if cht:
        bi, _, p = min(cht)
        out.append({"path": p, "kind": "cht", "label": "繁英" if bi else "繁體", "lang": "zh"})
    if not out and eng:
        _, _, p = min(eng)
        out.append({"path": p, "kind": "eng", "label": "英文", "lang": "en"})
    return out


def make_vtt(src, dst):
    """先解码成 UTF-8 临时文件再交给 ffmpeg 转 vtt（GBK/UTF-16 的 srt 直接喂 ffmpeg 会失败）"""
    text = decode_text(src)
    tmp = dst.with_suffix(".tmp.srt") if dst.suffix != ".srt" else dst
    tmp.write_text(text, encoding="utf-8")
    r = subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp), str(dst)],
                       capture_output=True, encoding="utf-8", errors="replace",
                       creationflags=CREATE_NO_WINDOW)
    if tmp != dst and tmp.exists():
        tmp.unlink()
    return r.returncode == 0


def clean_vtt(path):
    """去掉常见压制组/水印条目"""
    import clean_subs
    clean_subs.clean(path)


def prepare_subs(plan):
    import clean_subs  # noqa: F401  (确保模块可用)
    idx = json.loads(SUBS_INDEX.read_text(encoding="utf-8")) if SUBS_INDEX.exists() else {}
    done = 0
    for item in plan:
        d = os.path.dirname(item["path"])
        sel = pick_subs(d)
        item["subs"] = sel
        if not sel:
            continue
        SUBS_DIR.mkdir(parents=True, exist_ok=True)
        entries = []
        for s in sel:
            suffix = f".{s['kind']}" if len(sel) > 1 else ""
            fname = f"{item['id']}{suffix}.vtt"
            dst = SUBS_DIR / fname
            if not make_vtt(s["path"], dst):
                print(f"  [字幕失败] {item['id']} {os.path.basename(s['path'])}")
                continue
            clean_vtt(dst)
            n = dst.read_text(encoding="utf-8", errors="replace").count("-->")
            print(f"  [字幕] {fname}  {n} 条  （{s['label']}）")
            entries.append({"src": fname, "label": s["label"], "lang": s["lang"]})
            done += 1
        if entries:
            idx[item["id"]] = entries[0]["src"] if len(entries) == 1 else entries
    SUBS_INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"字幕完成：{done} 条")


# ────────────────────────── 封面 + 数据 ──────────────────────────
def extract_frame(video, out_jpg):
    dur = T.probe(video)[0]
    for frac in (0.30, 0.50, 0.15):
        t = max(10, int(dur * frac))
        r = subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error",
                            "-ss", str(t), "-i", video, "-frames:v", "1",
                            "-vf", "scale=1280:-2,format=yuv420p",
                            "-strict", "unofficial", "-q:v", "2", str(out_jpg)],
                           capture_output=True, encoding="utf-8", errors="replace",
                           creationflags=CREATE_NO_WINDOW)
        if r.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 8000:
            return True
    return False


def write_anime_js(item):
    j = lambda s: json.dumps(s, ensure_ascii=False)
    code = f'''/* {item["title"]} —— {item["titleEn"]} ({item["year"]})
 * 封面按约定自动读取：assets/cover/{item["id"]}.jpg（没有就回退占位图）*/
registerAnime({{
  "id": {j(item["id"])},
  "title": {j(item["title"])},
  "titleRomaji": {j(item["titleEn"])},
  "year": {item["year"]},
  "genres": ["动画"],
  "status": "已完结",
  "studio": "迪士尼",
  "release": {{
    "tag": "{TAG}",
    "file": "{item["id"]}.mp4"
  }},
  "episodeCount": 1,
  "episodeTitles": {{ "1": {j(item["title"])} }}
}});
'''
    (ANIME_DIR / f'{item["id"]}.js').write_text(code, encoding="utf-8")


def update_index(plan):
    txt = INDEX.read_text(encoding="utf-8")
    m = re.search(r"window\.__ANIME_FILES__\s*=\s*\[(.*?)\];", txt, re.S)
    if not m:
        sys.exit("index.js 里找不到 __ANIME_FILES__")
    files = set(re.findall(r'"([^"]+)"', m.group(1)))
    files.update(f'{x["id"]}.js' for x in plan)
    files = sorted(files)
    block = "window.__ANIME_FILES__ = [\n" + "".join(f'  "{f}",\n' for f in files) + "];"
    txt = txt[:m.start()] + block + txt[m.end():]
    INDEX.write_text(txt, encoding="utf-8")
    print(f"index.js 已登记 {len(files)} 部")


def prepare():
    plan = load_plan()
    frame_dir = ROOT / "_disney_frames"
    frame_dir.mkdir(exist_ok=True)
    for item in plan:
        src = item["cover_src"]
        if not src:
            tmp = frame_dir / f'{item["id"]}.jpg'
            if extract_frame(item["path"], tmp):
                src = str(tmp)
            else:
                print(f'  [截帧失败] {item["id"]}')
                continue
        make_cover(src, item["id"])
    print("封面完成")
    prepare_subs(plan)
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    for item in plan:
        write_anime_js(item)
    print(f"数据文件完成 {len(plan)} 部")
    update_index(plan)


# ────────────────────────── 转码 ──────────────────────────
def transcode_cmd(src, dst, vidx, aidx, hdr, kbps, hwdec):
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error"]
    if hwdec:
        cmd += ["-c:v", hwdec]
    cmd += ["-i", str(src), "-map", f"0:{vidx}"]
    cmd += ["-map", f"0:{aidx}"] if aidx is not None else ["-an"]
    cmd += ["-sn", "-dn", "-map_chapters", "-1"]
    if hdr:
        vf = ("scale=-2:720,zscale=t=linear:npl=100,format=gbrpf32le,"
              "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
              "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
        cmd += ["-vf", vf, "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    else:
        cmd += ["-vf", "scale=-2:720,format=yuv420p"]
    cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
            "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart", str(dst)]
    return cmd


def process_one(item, log, lock):
    src = item["path"]
    dst = OUT_DIR / f'{item["id"]}.mp4'
    dur, codec, w, h, hdr = T.probe(src)
    if dst.exists() and abs(T.probe_duration(dst) - dur) <= 5:
        return "skip"
    vidx, tracks = T.probe_streams(src)
    pick = T.pick_audio(tracks)
    aidx = pick["idx"] if pick else None
    kbps = T.target_bitrate(dur, MAX_BYTES)
    # 1080p hevc 用 GPU 解码更快（实测 3x），h264 仍用 CPU 解码更快
    hwdec = "hevc_cuvid" if codec == "hevc" else None
    t0 = time.time()
    cmd = transcode_cmd(src, dst, vidx, aidx, hdr, kbps, hwdec)
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                       creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0 and hwdec:
        cmd = transcode_cmd(src, dst, vidx, aidx, hdr, kbps, None)
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                           creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        Path("_transcode_err.log").write_text(" ".join(cmd) + "\n\n" + (r.stderr or ""), encoding="utf-8")
        with lock:
            log(f"[FAIL] {item['id']}  {r.stderr[-300:]}")
        return "fail"
    with lock:
        log(f"[OK] {item['id']}  {dst.stat().st_size / 2**20:.0f}MB  "
            f"{(time.time() - t0) / 60:.1f}分  音轨#{aidx} {codec}->720p {kbps}k")
    return "ok"


def transcode(workers=2, limit=0):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    plan = [x for x in load_plan() if x["action"] == "transcode"]
    if limit:
        plan = plan[:limit]
    log_path = ROOT / "_disney_tc.log"
    lock = threading.Lock()

    def log(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    log(f"=== 开始转码 {len(plan)} 部，workers={workers} ===")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda it: process_one(it, log, lock), plan))
    log(f"=== 转码结束 ok={results.count('ok')} skip={results.count('skip')} fail={results.count('fail')} ===")


# ────────────────────────── 上传 ──────────────────────────
def _api_retry(RU, method, path, body=None, tries=6):
    import urllib.error
    for i in range(tries):
        try:
            return RU.api(method, path, body)
        except Exception as e:
            print(f"  [API WARN] {type(e).__name__}: {e} 重试 {i + 1}/{tries}", flush=True)
            time.sleep(5 * (i + 1))
    sys.exit(f"GitHub API 不可达: {path}")


def _raw_upload(RU, upload_path, file_path, name, max_seconds=900):
    """同 release_upload.upload，但加 30s socket 超时 + 总耗时上限（卡住就放弃重连）"""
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
            if sent % (100 << 20) < (1 << 20):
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


def _list_assets(RU, rel_id):
    out = []
    page = 1
    while True:
        st, lst = _api_retry(RU, "GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/{rel_id}/assets?per_page=100&page={page}")
        if not isinstance(lst, list) or not lst:
            break
        out.extend(lst)
        if len(lst) < 100:
            break
        page += 1
    return out


def upload_all(wait=False):
    import release_upload as RU
    plan = load_plan()
    st, rel = _api_retry(RU, "GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/tags/{TAG}")
    if st != 200 or not isinstance(rel, dict):
        st, rel = _api_retry(RU, "POST", f"/repos/{RU.OWNER}/{RU.REPO}/releases", {
            "tag_name": TAG, "name": "迪士尼动画电影合集",
            "body": "迪士尼/皮克斯/梦工厂等经典动画电影（720p，单音轨）",
            "draft": False, "prerelease": False,
        })
        if st >= 300:
            sys.exit(f"建 Release 失败: {st} {rel}")
        print("新建 Release:", rel.get("id"))
    upload_path = re.sub(r"^https://[^/]+", "", rel["upload_url"].split("{")[0])

    while True:
        assets = _list_assets(RU, rel["id"])
        # 上次中断上传留下的 starter 资产占着名字，必须先删掉才能重传
        for a in assets:
            if a.get("state") != "uploaded":
                print(f"清理未完成资产 {a['name']} state={a.get('state')}", flush=True)
                _api_retry(RU, "DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
        existing = {a["name"] for a in assets if a.get("state") == "uploaded"}
        print(f"[{time.strftime('%H:%M:%S')}] 已有 assets {len(existing)}/{len(plan)}", flush=True)
        if len(existing) >= len(plan):
            print("全部上传完成", flush=True)
            return
        if any(a.get("state") != "uploaded" for a in assets):
            time.sleep(3)   # 删除后给 API 一点时间落地
            continue
        pending = 0
        for item in plan:
            name = item["id"] + ".mp4"
            if name in existing:
                continue
            f = item["path"] if item["action"] == "copy" else str(OUT_DIR / name)
            if not os.path.exists(f):
                pending += 1
                continue
            size = os.path.getsize(f)
            print(f"上传 {name} ({size / 2**30:.2f}GB)...", flush=True)
            t0 = time.time()
            ok = False
            for attempt in range(1, 4):
                try:
                    code, resp = _raw_upload(RU, upload_path, f, name)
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
            print(f"上传批次结束；尚未产出 {pending} 个", flush=True)
            return
        print(f"本轮结束；尚未产出 {pending} 个，120s 后重试", flush=True)
        time.sleep(120)


if __name__ == "__main__":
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
