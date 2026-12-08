#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上传文件到 GitHub Releases（直连 + 上传域名 IP 固定，绕过本机 DNS 污染）

用法: python release_upload.py <tag> <文件1> [文件2 ...]
支持 "路径@@目标名"
"""
import http.client
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.request

OWNER, REPO = "yetanshixin", "animation"
API = "https://api.github.com"
UPLOAD_HOST = "uploads.github.com"
UPLOAD_IP = "20.205.243.161"      # 实测可用（2026-12-08）
CHUNK = 1 << 20                    # 1MB


def token():
    out = subprocess.run(["git", "remote", "get-url", "origin"],
                         capture_output=True, encoding="utf-8", errors="replace").stdout or ""
    m = re.search(r"https://([^:]+):([^@]+)@github\.com", out)
    if not m:
        sys.exit("无法从 git remote 解析 token")
    return m.group(2)


TOKEN = token()


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", f"token {TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "anime-upload")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def upload(upload_path, file_path, name):
    """直连固定 IP 流式上传；用 socket 手动建连以保证 SNI 为真实域名"""
    import socket

    size = os.path.getsize(file_path)
    sep = "&" if "?" in upload_path else "?"
    path = f"{upload_path}{sep}name={urllib.parse.quote(name)}"

    ctx = ssl.create_default_context()
    sock = socket.create_connection((UPLOAD_IP, 443), timeout=60)
    tls = ctx.wrap_socket(sock, server_hostname=UPLOAD_HOST)

    head = (
        f"POST {path} HTTP/1.1\r\n"
        f"Host: {UPLOAD_HOST}\r\n"
        f"Authorization: token {TOKEN}\r\n"
        "Accept: application/vnd.github+json\r\n"
        "User-Agent: anime-upload\r\n"
        "Content-Type: application/octet-stream\r\n"
        f"Content-Length: {size}\r\n"
        "Connection: close\r\n\r\n"
    ).encode()
    tls.sendall(head)

    sent = 0
    with open(file_path, "rb") as f:
        while sent < size:
            buf = f.read(CHUNK)
            if not buf:
                break
            tls.sendall(buf)
            sent += len(buf)
            if sent % (100 * CHUNK) < CHUNK:
                print(f"    {sent/1048576:.0f}/{size/1048576:.0f} MB", flush=True)

    raw = b""
    while True:
        d = tls.recv(65536)
        if not d:
            break
        raw += d
    tls.close()
    head_txt = raw.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace")
    code = int(head_txt.split()[1]) if head_txt.startswith("HTTP") else 0
    return code, raw[-300:].decode("utf-8", "replace")


def main():
    if len(sys.argv) < 3:
        sys.exit("用法: python release_upload.py <tag> <files...>")
    tag, files = sys.argv[1], sys.argv[2:]
    print(f"Repo: {OWNER}/{REPO}  Tag: {tag}")

    st, rel = api("GET", f"/repos/{OWNER}/{REPO}/releases/tags/{tag}")
    if st == 200 and rel.get("id"):
        print("复用 Release:", rel["id"])
    else:
        st, rel = api("POST", f"/repos/{OWNER}/{REPO}/releases", {
            "tag_name": tag, "name": tag, "body": "视频资源",
            "draft": False, "prerelease": False,
        })
        if st >= 300:
            sys.exit(f"建 Release 失败: {st} {rel}")
        print("新建 Release:", rel["id"])

    upload_path = rel["upload_url"].split("{")[0]
    upload_path = re.sub(r"^https://[^/]+", "", upload_path)   # 只保留路径

    st, lst = api("GET", f"/repos/{OWNER}/{REPO}/releases/{rel['id']}/assets?per_page=100")
    existing = {a["name"] for a in (lst or [])} if isinstance(lst, list) else set()
    print("已有 assets:", len(existing))

    for spec in files:
        f, _, custom = spec.partition("@@")
        if not os.path.exists(f):
            print("跳过(不存在):", f)
            continue
        ext = os.path.splitext(f)[1]
        base = os.path.splitext(os.path.basename(f))[0]
        name = custom or re.sub(r"-+", "-", re.sub(r"[^\w.-]+", "-", base)).strip("-").lower() + ext.lower()
        size = os.path.getsize(f)
        if name in existing:
            print("已存在，跳过:", name)
            continue
        print(f"上传 {name} ({size/1073741824:.2f} GB)...", flush=True)
        t0 = time.time()
        for attempt in range(1, 4):
            try:
                code, resp = upload(upload_path, f, name)
            except Exception as e:
                print(f"  [WARN] {type(e).__name__}: {e}  重试 {attempt}/3", flush=True)
                time.sleep(8)
                continue
            if code < 300:
                print(f"  [OK] {name}  用时 {(time.time()-t0)/60:.1f} 分", flush=True)
                break
            print(f"  [WARN] {code}: {resp[:180]}  重试 {attempt}/3", flush=True)
            time.sleep(8)
        else:
            print(f"  [FAIL] {name}", flush=True)

    print("完成")


if __name__ == "__main__":
    main()
