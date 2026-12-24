#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
番剧馆 · Cloudflare 优选 IP 池维护脚本

背景：*.pages.dev 的公共 DNS 固定解析到 172.66.44.86 / 172.66.47.170，
      这两个 anycast IP 在本机走洛杉矶(LAX)机房，国内只有几 KB/s；
      同样的 hostname 指到香港(HKG)段 IP 能跑 0.5~5 MB/s。

做法：扫描 Cloudflare IPv4，用真实 hostname 做 TLS+SNI 测速，
      把最快的若干个写进 hosts 标记块，然后刷新 DNS 缓存。

用法：
  python optimize_ip.py              # 只扫描并打印排名，不改 hosts
  python optimize_ip.py --apply      # 扫描后写入 hosts（需管理员权限）
  python optimize_ip.py --fast --apply   # 跳过扫描，直接用内置优选列表写
  python optimize_ip.py --wide       # 扩大扫描范围（更慢，约 2 分钟）
  python optimize_ip.py --restore    # 从 hosts 里移除脚本写入的标记块

建议把它挂到 Windows 计划任务，每 6 小时跑一次 --fast --apply。
"""

import argparse
import concurrent.futures as cf
import os
import re
import socket
import ssl
import subprocess
import sys
import time

# ── 配置 ──────────────────────────────────────────────────────────────────
HOST = "anime-proxy-pages.pages.dev"   # 要加速的域名
PATH = "/v1/ep001.mp4"                 # 用来测速的探针文件
PROBE_BYTES = 2 * 1024 * 1024          # 每次最多读 2MB
PROBE_TIMEOUT = 6.0                    # 单次探测超时（秒）
MIN_KBPS = 250                         # 低于这个速度视为不可用
TOP_N = 2                              # 写进 hosts 的 IP 数量
HOSTS = r"C:\Windows\System32\drivers\etc\hosts"
BEGIN = "# >>> animehub-ip-pool >>>"
END = "# <<< animehub-ip-pool <<<"

# 内置优选列表（实测走香港 HKG、长期可用），--fast 时直接使用
FAST_LIST = [
    "104.26.3.33", "104.26.1.1", "104.26.2.201", "104.26.3.101",
    "162.159.140.101", "162.159.140.33", "162.159.141.201",
    "172.67.73.1", "172.67.75.1", "172.67.74.1",
]

# 扫描种子：每个 /24 取 8 个点，覆盖实测走 HKG 的网段
SCAN_PREFIXES = [
    "104.26.0", "104.26.1", "104.26.2", "104.26.3",
    "162.158.0", "162.159.136", "162.159.137", "162.159.140", "162.159.141",
    "172.67.72", "172.67.73", "172.67.74", "172.67.75", "172.67.76",
    "188.114.96", "188.114.97", "198.41.128", "172.64.80",
]
WIDE_PREFIXES = SCAN_PREFIXES + [
    "104.16.0", "104.17.0", "104.18.0", "104.19.0", "104.20.0",
    "104.21.0", "104.22.0", "104.23.0", "104.24.0", "104.25.0",
    "172.64.0", "172.65.0", "172.66.0", "172.66.40", "172.68.0", "172.69.0",
]
LAST_OCTETS = (1, 33, 65, 97, 129, 161, 193, 225)

SSL_CTX = ssl.create_default_context()


# ── 测速 ──────────────────────────────────────────────────────────────────
def probe(ip):
    """TLS+SNI 连到 ip，读 PROBE_BYTES，返回 (ip, ok, kbps)。"""
    t0 = time.time()
    try:
        sock = socket.create_connection((ip, 443), timeout=PROBE_TIMEOUT)
        sock = SSL_CTX.wrap_socket(sock, server_hostname=HOST)
        req = (
            f"GET {PATH} HTTP/1.1\r\n"
            f"Host: {HOST}\r\n"
            f"Range: bytes=0-{PROBE_BYTES - 1}\r\n"
            f"User-Agent: Mozilla/5.0\r\n"
            f"Connection: close\r\n\r\n"
        )
        sock.sendall(req.encode())
        got = 0
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(4096)
            if not chunk:
                break
            head += chunk
        # 只接受 200 / 206
        status = head.split(b" ", 2)[1] if b" " in head else b"000"
        if status not in (b"200", b"206"):
            sock.close()
            return (ip, False, 0.0)
        got = len(head)
        while got < PROBE_BYTES:
            chunk = sock.recv(65536)
            if not chunk:
                break
            got += len(chunk)
            if time.time() - t0 > PROBE_TIMEOUT:
                break
        sock.close()
        dt = max(time.time() - t0, 0.001)
        return (ip, True, got / dt / 1024)
    except Exception:
        return (ip, False, 0.0)


def scan(prefixes, workers=48):
    ips = [f"{p}.{o}" for p in prefixes for o in LAST_OCTETS]
    print(f"探测 {len(ips)} 个候选 IP（{workers} 并发）...", flush=True)
    results = []
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for ip, ok, kb in ex.map(probe, ips):
            if ok:
                results.append((ip, kb))
    results.sort(key=lambda x: -x[1])
    return results


def pick(top_n=TOP_N):
    print(f"用内置列表测速（{len(FAST_LIST)} 个）...", flush=True)
    with cf.ThreadPoolExecutor(max_workers=16) as ex:
        got = [r for r in ex.map(probe, FAST_LIST) if r[1]]
    got.sort(key=lambda x: -x[2])
    return [(ip, kb) for ip, _, kb in got][:top_n]


# ── hosts 读写 ────────────────────────────────────────────────────────────
def _read_hosts():
    try:
        with open(HOSTS, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except PermissionError:
        return None
    except FileNotFoundError:
        sys.exit(f"[错误] 找不到 {HOSTS}")


def build_block(ips):
    lines = [BEGIN, "# 由 optimize_ip.py 自动生成，请勿手改"]
    for ip in ips:
        lines.append(f"{ip:<16} {HOST}")
    lines.append(END)
    return "\n".join(lines)


def print_snippet(ips):
    """无权限时输出可手动粘贴的片段。"""
    print("\n" + "=" * 66)
    print(f"无法自动写入（需要管理员权限）。请手动操作：")
    print(f"  1. 用【管理员】身份打开记事本")
    print(f"  2. 打开文件 {HOSTS}")
    print(f"  3. 把下面这段追加到文件末尾并保存")
    print("=" * 66)
    print(build_block(ips))
    print("=" * 66)
    print("或者直接双击运行同目录的 apply_ip.bat（会自动提权）")


def _strip_block(text):
    pat = re.compile(
        re.escape(BEGIN) + r".*?" + re.escape(END) + r"\r?\n?", re.S
    )
    return pat.sub("", text)


def write_hosts(ips):
    text = _read_hosts()
    if text is None:
        print_snippet(ips)
        return False
    text = _strip_block(text)
    if not text.endswith("\n"):
        text += "\n"
    new = text + build_block(ips) + "\n"
    try:
        with open(HOSTS, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(new)
    except PermissionError:
        print_snippet(ips)
        return False
    print(f"[OK] 已写入 hosts：{', '.join(ips)}")
    flush_dns()
    return True


def flush_dns():
    for cmd in (["ipconfig", "/flushdns"],):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            print("[OK] DNS 缓存已刷新（浏览器如果还慢，重启浏览器）")
        else:
            print("[警告] flushdns 失败：", (r.stderr or "").strip()[:200])


def restore():
    text = _read_hosts()
    if text is None:
        sys.exit(f"[错误] 无权限读写 {HOSTS}，请用管理员身份运行")
    text = _strip_block(text)
    try:
        with open(HOSTS, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(text)
    except PermissionError:
        sys.exit(f"[错误] 无权限写入 {HOSTS}，请用管理员身份运行")
    print("[OK] 已移除 hosts 中的优选块")
    flush_dns()


# ── 验证 ──────────────────────────────────────────────────────────────────
def verify():
    """用真实 hostname 下载 2MB，确认 hosts 生效。"""
    t0 = time.time()
    try:
        ip = socket.gethostbyname(HOST)
        sock = socket.create_connection((ip, 443), timeout=8)
        sock = SSL_CTX.wrap_socket(sock, server_hostname=HOST)
        sock.sendall((
            f"GET {PATH} HTTP/1.1\r\nHost: {HOST}\r\n"
            f"Range: bytes=0-{PROBE_BYTES - 1}\r\nConnection: close\r\n\r\n"
        ).encode())
        got = 0
        while got < PROBE_BYTES:
            b = sock.recv(65536)
            if not b:
                break
            got += len(b)
        sock.close()
        dt = max(time.time() - t0, 0.001)
        print(f"[验证] {HOST} -> {ip}，{got / dt / 1024:.0f} KB/s")
    except Exception as e:
        print(f"[验证] 失败：{e}")


# ── 主流程 ────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="Cloudflare 优选 IP 池维护")
    ap.add_argument("--apply", action="store_true", help="写入 hosts")
    ap.add_argument("--fast", action="store_true", help="跳过扫描，用内置列表")
    ap.add_argument("--wide", action="store_true", help="扩大扫描范围")
    ap.add_argument("--top", type=int, default=TOP_N, help="写入 IP 数量")
    ap.add_argument("--restore", action="store_true", help="移除 hosts 中的优选块")
    args = ap.parse_args()

    if args.restore:
        restore()
        return

    if args.fast:
        ranked = pick(args.top)
    else:
        prefixes = WIDE_PREFIXES if args.wide else SCAN_PREFIXES
        ranked = scan(prefixes)[:max(args.top * 3, 6)]

    if not ranked:
        sys.exit("[失败] 没有可用 IP（网络异常？），hosts 未改动")

    print("\n排名：")
    for i, (ip, kb) in enumerate(ranked[:10], 1):
        print(f"  {i:2d}. {ip:18s} {kb:8.0f} KB/s")

    good = [ip for ip, kb in ranked if kb >= MIN_KBPS][: args.top]
    if not good:
        print(f"[警告] 没有 IP 达到 {MIN_KBPS} KB/s 阈值，用最快的 {args.top} 个兜底")
        good = [ip for ip, _ in ranked[: args.top]]

    print(f"\n选定：{', '.join(good)}")
    if args.apply:
        if write_hosts(good):
            verify()
    else:
        print("（未写 hosts，加 --apply 生效）")


if __name__ == "__main__":
    main()
