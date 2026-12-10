#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
源测速：对本站同一集的所有候选源做 TCP+吞吐测速，输出速度排名。
用法：
    python 测速.py            # 测第 1 集
    python 测速.py 5          # 测第 5 集
注意：请在「关闭 VPN/代理」的情况下运行，得到的才是你家真实宽带的速度。
"""
import subprocess, sys, os, statistics

# 兼容 Windows GBK 控制台：强制 utf-8 输出，避免中文/符号乱码或报错
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
DEVNULL = os.devnull  # Windows='nul'，类 Unix='/dev/null'

# 与 js/common.js 的 buildSources 保持一致；改源时两边同步
TAG = "v1"
FILE = "ep{ep3}.mp4"
GH = "https://github.com/yetanshixin/animation/releases/download"
PAGES = "https://anime-proxy-pages.pages.dev"

SOURCES = [
    ("gh-proxy",   "https://gh-proxy.com/{origin}"),
    ("ghfast",     "https://ghfast.top/{origin}"),
    ("ghproxy.net","https://ghproxy.net/{origin}"),
    ("pages.dev",  PAGES + "/" + TAG + "/{file}"),
    ("直链github", "{origin}"),
]

def build(ep):
    file = FILE.replace("{ep3}", f"{ep:03d}")
    origin = f"{GH}/{TAG}/{file}"
    out = []
    for name, tpl in SOURCES:
        out.append((name, tpl.format(origin=origin, file=file)))
    return out

def measure(url, rounds=2, cap=2 * 1024 * 1024, timeout=25):
    """返回 (best_speed_Bps, best_ttfb, code)。用 curl 流式读 cap 字节。"""
    best_speed = 0.0
    best_ttfb = None
    last_code = "ERR"
    for _ in range(rounds):
        r = subprocess.run([
            "curl", "-sL", "-o", DEVNULL,
            "-w", "%{http_code} %{time_starttransfer} %{speed_download}",
            "--max-time", str(timeout),
            "-r", f"0-{cap-1}", url,
        ], capture_output=True, text=True, encoding="utf-8", errors="replace")
        parts = (r.stdout or "").split()
        if len(parts) == 3:
            code, ttfb, spd = parts[0], float(parts[1]), float(parts[2])
            last_code = code
            if spd > best_speed:
                best_speed = spd
            if ttfb > 0 and (best_ttfb is None or ttfb < best_ttfb):
                best_ttfb = ttfb
    return best_speed, best_ttfb, last_code

def fmt_speed(b):
    if b >= 1024 * 1024:
        return f"{b/1024/1024:.2f} MB/s"
    return f"{b/1024:.0f} KB/s"

def main():
    ep = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    print(f"正在测速 第 {ep} 集（关闭 VPN 后运行才是真实宽带速度）...\n")
    results = []
    for name, url in build(ep):
        print(f"  测试 {name} ...", end="", flush=True)
        spd, ttfb, code = measure(url)
        ok = code in ("200", "206")
        results.append((name, spd, ttfb, code, ok))
        print(f" {fmt_speed(spd) if ok else '失败('+code+')'}")

    results.sort(key=lambda x: (not x[4], -x[1]))
    print("\n================ 速度排名（从快到慢）================")
    print(f"{'排名':<4}{'源':<14}{'稳态速度':<14}{'首字节':<10}{'状态'}")
    print("-" * 56)
    for i, (name, spd, ttfb, code, ok) in enumerate(results, 1):
        t = f"{ttfb:.2f}s" if ttfb is not None else "-"
        st = "OK" if ok else f"FAIL {code}"
        print(f"{i:<4}{name:<14}{fmt_speed(spd) if ok else '-':<14}{t:<10}{st}")
    print("\n建议：把排名第 1 的源在 js/common.js 的 GH_PROXIES 里调到最前。")

if __name__ == "__main__":
    main()
