#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中华小当家（1997）52 集接入与上传：
  python cooking_upload.py prepare   → 数据文件 + 封面 + 登记 index
  python cooking_upload.py upload    → 上传 52 集到 Release tag=cooking-master-boy（可重复续传）
每集标题取自 H:/小当家 的文件名。
"""
import argparse
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from add_anime import make_cover, register_in_index  # noqa: E402
import release_upload as RU                          # noqa: E402

SRC_DIR = Path(r"H:/中华一番")
TITLE_DIR = Path(r"H:/小当家")
POSTER = SRC_DIR / "a_50169508_m_601_m8_195_260.webp"
TAG = "cooking-master-boy"
ANIME_ID = "cooking-master-boy-1997"
ANIME_DIR = ROOT / "data" / "animes"
INDEX = ANIME_DIR / "index.js"

INFO = {
    "id": ANIME_ID,
    "title": "中华小当家",
    "titleRomaji": "Cooking Master Boy",
    "year": 1997,
    "genres": ["美食", "热血", "成长"],
    "status": "已完结",
    "studio": "日本动画公司",
    "summary": "又名《中华一番》。改编自小川悦司同名漫画，19 世纪清朝“料理大战”时代，"
               "少年刘昴星（小当家）在母亲去世后前往广州阳泉酒家学艺，凭天赋与创意一路挑战名厨，"
               "朝着特级厨师的目标成长。",
    "release": {"tag": TAG, "file": f"{TAG}-ep{{ep3}}.mp4"},
    "episodeCount": 52,
}


def scan_episodes():
    eps = {}
    for f in SRC_DIR.iterdir():
        m = re.search(r"\.E(\d{2,3})\.\d+p\..*\.mp4$", f.name, re.I)
        if m:
            eps[int(m.group(1))] = f
    return eps


def scan_titles():
    titles = {}
    for f in TITLE_DIR.iterdir():
        if not f.name.lower().endswith(".mp4"):
            continue
        m = re.match(r"中华小当家\s*(\d+)\s*(.+)\.mp4$", f.name)
        if m:
            titles[int(m.group(1))] = m.group(2).strip()
    return titles


def load_plan():
    eps = scan_episodes()
    titles = scan_titles()
    missing = [n for n in range(1, 53) if n not in eps or n not in titles]
    if missing:
        sys.exit(f"缺少集数或标题: {missing}")
    return [
        {"ep": n, "title": titles[n], "path": str(eps[n]),
         "name": f"{TAG}-ep{n:03d}.mp4"}
        for n in range(1, 53)
    ]


def write_anime_js(plan):
    data = dict(INFO)
    data["episodeTitles"] = {str(x["ep"]): x["title"] for x in plan}
    code = f'''/* {INFO["title"]} —— {INFO["titleRomaji"]} ({INFO["year"]})
 * 封面按约定自动读取：assets/cover/{ANIME_ID}.jpg */
registerAnime({json.dumps(data, ensure_ascii=False, indent=2)});
'''
    (ANIME_DIR / f"{ANIME_ID}.js").write_text(code, encoding="utf-8")


def prepare():
    plan = load_plan()
    make_cover(POSTER, ANIME_ID)
    write_anime_js(plan)
    register_in_index(f"{ANIME_ID}.js")
    print(f"数据文件与封面完成，共 {len(plan)} 集")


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


def upload_all(wait=False):
    plan = load_plan()
    st, rel = _api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/tags/{TAG}")
    if st != 200 or not isinstance(rel, dict):
        st, rel = _api_retry("POST", f"/repos/{RU.OWNER}/{RU.REPO}/releases", {
            "tag_name": TAG, "name": "中华小当家（1997）",
            "body": "中华小当家 52 集 1080p（KKTV WEB-DL）",
            "draft": False, "prerelease": False,
        })
        if st >= 300:
            sys.exit(f"建 Release 失败: {st} {rel}")
        print("新建 Release:", rel.get("id"), flush=True)
    upload_path = re.sub(r"^https://[^/]+", "", rel["upload_url"].split("{")[0])

    while True:
        assets = _list_assets(rel["id"])
        for a in assets:
            if a.get("state") != "uploaded":
                print(f"清理未完成资产 {a['name']} state={a.get('state')}", flush=True)
                _api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
        existing = {a["name"] for a in assets if a.get("state") == "uploaded"}
        print(f"[{time.strftime('%H:%M:%S')}] 已有 assets {len(existing)}/{len(plan)}", flush=True)
        if len(existing) >= len(plan):
            print("全部上传完成", flush=True)
            return
        if any(a.get("state") != "uploaded" for a in assets):
            time.sleep(3)
            continue
        pending = 0
        for item in plan:
            name = item["name"]
            if name in existing:
                continue
            f = item["path"]
            if not os.path.exists(f):
                pending += 1
                continue
            size = os.path.getsize(f)
            print(f"上传 {name} ({size / 2**20:.0f}MB)...", flush=True)
            t0, ok = time.time(), False
            for attempt in range(1, 4):
                try:
                    code, resp = _raw_upload(upload_path, f, name)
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
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "upload"])
    ap.add_argument("--wait", action="store_true")
    a = ap.parse_args()
    if a.cmd == "prepare":
        prepare()
    else:
        upload_all(a.wait)
