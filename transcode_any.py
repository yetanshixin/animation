#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
通用转码：任意视频 → H.264 mp4，自动把码率压到 GitHub Releases 2GB 限制以内

用法
----
  python transcode_any.py <输入文件或目录> [选项]

输入是目录时，处理目录下所有视频文件（.mkv .mp4 .avi .mov .ts .m2ts）。

选项
----
  --out DIR         输出目录，默认 _transcoded
  --max-gb N        单文件大小上限（GB），默认 1.85
  --height N        纵向分辨率，默认 720（宽高比自适应，宽度取偶数）
  --cpu             用 CPU 转码（libx264），默认用 NVIDIA 显卡加速
  --no-skip         即使源文件已经是小于上限的 mp4 也强制重转
  --test-seconds N  只转前 N 秒，用于快速验证参数（默认不限制）

示例
----
  # 剧场版单文件
  python transcode_any.py "D:/片子/你的名字.mkv" --out _transcoded

  # TV 番整季（目录里 12 个 mkv）
  python transcode_any.py "D:/片子/某番/" --out _transcoded

  # 快速试一下参数对不对（只转 30 秒）
  python transcode_any.py "D:/片子/x.mkv" --test-seconds 30
"""
import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

FFMPEG = r"D:/develop/Python/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe"
VIDEO_EXT = {".mkv", ".mp4", ".avi", ".mov", ".ts", ".m2ts", ".wmv", ".flv", ".webm"}
AUDIO_KBPS = 128
MAX_BITRATE_KBPS = 2600


def check_ffmpeg():
    if not Path(FFMPEG).exists():
        sys.exit(f"[错误] 找不到 ffmpeg：{FFMPEG}\n安装：pip install imageio-ffmpeg")
    r = subprocess.run([FFMPEG, "-hide_banner", "-version"],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode == 0


def probe(path):
    """返回 (时长秒, 视频编码, 宽, 高)"""
    out = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)],
                         capture_output=True, encoding="utf-8", errors="replace").stderr
    dur = 0
    m = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", out)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    codec, w, h = "", 0, 0
    vm = re.search(r"Video:\s*([a-zA-Z0-9_]+).*?(\d{2,5})x(\d{2,5})", out)
    if vm:
        codec, w, h = vm.group(1).lower(), int(vm.group(2)), int(vm.group(3))
    return dur, codec, w, h


def target_bitrate(dur, max_bytes):
    """按时长算总码率预算，扣掉音频，限制上限"""
    if dur <= 0:
        return 1500
    total = max_bytes * 8 / dur / 1000
    v = int(min(total - AUDIO_KBPS, MAX_BITRATE_KBPS))
    return max(v, 600)


def build_cmd(src, dst, v_kbps, height, use_cpu, limit):
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
    if limit:
        cmd += ["-t", str(limit)]
    cmd += ["-i", str(src), "-vf", f"scale=-2:{height}"]
    if use_cpu:
        cmd += ["-c:v", "libx264", "-preset", "medium",
                "-b:v", f"{v_kbps}k", "-maxrate", f"{v_kbps}k",
                "-bufsize", f"{v_kbps * 2}k", "-profile:v", "high",
                "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                "-b:v", f"{v_kbps}k", "-maxrate", f"{v_kbps}k",
                "-bufsize", f"{v_kbps * 2}k", "-profile:v", "high",
                "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-ac", "2",
            "-movflags", "+faststart", str(dst)]
    return cmd


def collect(src):
    src = Path(src)
    if src.is_file():
        return [src]
    if src.is_dir():
        files = sorted(p for p in src.iterdir()
                       if p.is_file() and p.suffix.lower() in VIDEO_EXT)
        if not files:
            sys.exit(f"[错误] 目录里没有视频文件：{src}")
        return files
    sys.exit(f"[错误] 路径不存在：{src}")


def human(n):
    return f"{n / 1048576:.0f}MB" if n < 1073741824 else f"{n / 1073741824:.2f}GB"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="输入文件或目录")
    ap.add_argument("--out", default="_transcoded")
    ap.add_argument("--max-gb", type=float, default=1.85)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--no-skip", action="store_true")
    ap.add_argument("--test-seconds", type=int, default=0)
    a = ap.parse_args()

    if not check_ffmpeg():
        sys.exit("[错误] ffmpeg 无法运行")

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    max_bytes = int(a.max_gb * 1024 ** 3)
    files = collect(a.src)

    print(f"共 {len(files)} 个文件，输出到 {out_dir}/，上限 {a.max_gb}GB，"
          f"{'CPU' if a.cpu else 'NVENC'} 编码")
    print("-" * 60)

    ok = fail = skip = 0
    t_all = time.time()

    for i, src in enumerate(files, 1):
        dst = out_dir / (src.stem + ".mp4")
        size = src.stat().st_size

        # 已经是能直接上传的 mp4 → 复制
        if (not a.no_skip and not a.test_seconds
                and src.suffix.lower() == ".mp4" and size < max_bytes):
            if not dst.exists() or dst.stat().st_size != size:
                shutil.copy2(src, dst)
            print(f"[{i}/{len(files)}] 跳过转码（源已是 {human(size)} 的 mp4）→ {dst.name}")
            skip += 1
            continue

        dur, codec, w, h = probe(src)
        if dur <= 0:
            print(f"[{i}/{len(files)}] [跳过] 读不出时长：{src.name}")
            fail += 1
            continue

        kbps = target_bitrate(dur, max_bytes)
        print(f"[{i}/{len(files)}] {src.name}  {w}x{h} {codec}  {dur // 60}分  → {kbps}k")
        t0 = time.time()
        r = subprocess.run(build_cmd(src, dst, kbps, a.height, a.cpu, a.test_seconds),
                           capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            print(f"   [失败] {r.stderr[-300:]}")
            fail += 1
            continue

        out_size = dst.stat().st_size
        flag = "" if out_size < max_bytes else "  [超限！请降低 --max-gb 或 --height]"
        print(f"   [完成] {human(out_size)}  用时 {(time.time() - t0) / 60:.1f} 分{flag}")
        ok += 1

    print("-" * 60)
    print(f"转码 {ok}，复制 {skip}，失败 {fail}，总用时 {(time.time() - t_all) / 60:.1f} 分钟")
    print(f"输出目录：{out_dir.resolve()}")


if __name__ == "__main__":
    main()
