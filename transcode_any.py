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
  --max-gb N        单文件大小上限（GB），默认 1.80
  --height N        目标高度，默认 0 = 保持源分辨率（能多高清就多高清，源 4K 则 2160p）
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
MAX_BITRATE_KBPS = 5000


def check_ffmpeg():
    if not Path(FFMPEG).exists():
        sys.exit(f"[错误] 找不到 ffmpeg：{FFMPEG}\n安装：pip install imageio-ffmpeg")
    r = subprocess.run([FFMPEG, "-hide_banner", "-version"],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode == 0


def probe(path):
    """返回 (时长秒, 视频编码, 宽, 高, 是否HDR)"""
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
    # HDR 源（PQ / HLG / bt2020）转 8bit SDR 必须 tonemap，否则画面发灰发暗
    hdr = bool(re.search(r"Video:.*(smpte2084|arib-std-b67|bt2020)", out))
    return dur, codec, w, h, hdr


def target_bitrate(dur, max_bytes):
    """按时长算总码率预算，扣掉音频，限制上限"""
    if dur <= 0:
        return 1500
    total = max_bytes * 8 / dur / 1000
    v = int(min(total - AUDIO_KBPS, MAX_BITRATE_KBPS))
    return max(v, 600)


# 中文音轨识别关键词（language 标签或标题命中任一即可）
ZH_HINTS = ("chi", "zho", "mandarin", "chinese", "国配", "国语", "中文", "普通话", "简体", "繁体")


def probe_streams(path):
    """解析 ffmpeg -i 输出：返回 (视频流索引, 音轨列表)
    音轨项：{idx, lang, codec, ch, title}
    """
    out = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)],
                         capture_output=True, encoding="utf-8", errors="replace").stderr
    vidx, tracks, cur, got_video = 0, [], None, False
    for line in out.splitlines():
        # mp4 流标识形如 Stream #0:1[0x2](eng): Audio: aac (LC) (mp4a / ...), 48000 Hz, ...
        # 必须允许 [0x2] 和多段括号描述，否则 mp4 的音轨一条也解析不出来
        m = re.search(r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\(([^)]+)\))?: Audio: (\w+)(?: \([^)]*\))*,.*?(\d+ Hz)(?:, ([^,]+))?", line)
        if m:
            cur = {"idx": int(m.group(1)), "lang": (m.group(2) or "").lower(),
                   "codec": m.group(3), "ch": (m.group(5) or "").strip(), "title": ""}
            tracks.append(cur)
            continue
        if line.strip().startswith("Stream #0:"):
            # 只认第一个非 attached_pic 的视频流（mkv 内嵌封面也是 Video 流）
            vm = re.search(r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\([^)]*\))?: Video:", line)
            if vm and not got_video and "attached pic" not in line:
                vidx = int(vm.group(1))
                got_video = True
            cur = None
            continue
        if cur is not None:
            # mp4 的国/英语轨名字常写在 handler_name 里；mkv 写在 title 里，两边都收
            t = re.search(r"\b(?:title|handler_name)\s*:\s*(.+)", line)
            if t:
                cur["title"] = (cur["title"] + " " + t.group(1).strip()).strip()
    return vidx, tracks


def pick_audio(tracks, want=None):
    """want 为 ffmpeg 流索引（#0:N 的 N）；None 时自动选中文，挑不到退回第一条"""
    if not tracks:
        return None
    if want is not None:
        hit = next((t for t in tracks if t["idx"] == want), None)
        if hit:
            return hit
        return pick_audio(tracks)   # 指定索引不存在 → 回退自动
    for t in tracks:
        blob = f'{t["lang"]} {t["title"]}'.lower()
        if any(k in blob for k in ZH_HINTS):
            return t
    return tracks[0]


def build_cmd(src, dst, v_kbps, height, use_cpu, limit, vidx=0, aidx=None, hdr=False):
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
    if limit:
        cmd += ["-t", str(limit)]
    # 显式 -map：不写的话 ffmpeg 会挑"声道最多码率最高"的音轨（通常是英语 TrueHD）
    cmd += ["-i", str(src), "-map", f"0:{vidx}"]
    if aidx is None:
        cmd += ["-an"]
    else:
        cmd += ["-map", f"0:{aidx}"]
    cmd += ["-sn", "-dn", "-map_chapters", "-1"]   # 不复制字幕/数据流/章节（PGS 和章节塞进 mp4 会变成无效 bin_data 轨）
    scale = f"scale=-2:{height}," if height else ""
    if hdr:
        # HDR(PQ/HLG) → SDR BT.709：线性化 → Hable 色调映射 → 回 bt709
        vf = (f"{scale}zscale=t=linear:npl=100,format=gbrpf32le,"
              "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
              "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
        cmd += ["-vf", vf, "-color_primaries", "bt709",
                "-color_trc", "bt709", "-colorspace", "bt709"]
    else:
        cmd += ["-vf", f"{scale}format=yuv420p"]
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


def ep_num(p: Path):
    """从文件名提取集号用于排序：E01 / [07] / 第03话；提不到返回大数排后面"""
    s = p.stem
    m = (re.search(r"[EePp](\d{1,3})", s) or re.search(r"\[(\d{1,3})\]", s)
         or re.search(r"第\s*(\d{1,3})\s*[话集]", s))
    return int(m.group(1)) if m else 9999


def collect(src):
    src = Path(src)
    if src.is_file():
        return [src]
    if src.is_dir():
        files = sorted((p for p in src.iterdir()
                        if p.is_file() and p.suffix.lower() in VIDEO_EXT),
                       key=lambda p: (ep_num(p), p.name.lower()))
        if not files:
            sys.exit(f"[错误] 目录里没有视频文件：{src}")
        return files
    sys.exit(f"[错误] 路径不存在：{src}")


def human(n):
    return f"{n / 1048576:.0f}MB" if n < 1073741824 else f"{n / 1073741824:.2f}GB"


def probe_duration(path):
    """只取时长（秒），用于断点续传校验"""
    out = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)],
                         capture_output=True, encoding="utf-8", errors="replace").stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", out)
    if not m:
        return 0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="输入文件或目录")
    ap.add_argument("--out", default="_transcoded")
    ap.add_argument("--max-gb", type=float, default=1.80,
                    help="单文件体积预算上限（GB），默认 1.80，确保不超过 GitHub 2GB 限制")
    ap.add_argument("--height", type=int, default=0,
                    help="目标高度；默认 0 = 保持源分辨率（不降采样，最高按 2160p 处理）")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--no-skip", action="store_true")
    ap.add_argument("--test-seconds", type=int, default=0)
    ap.add_argument("--audio", type=int, default=None,
                    help="指定音轨（ffmpeg 流索引，如 3 表示 #0:3）；默认自动选中文")
    ap.add_argument("--list-audio", action="store_true", help="只列出每个文件的音轨后退出")
    ap.add_argument("--name-tpl", default="",
                    help="输出文件名模板，{n3}/{n2}/{n} = 按顺序集号，如 arcane-s1-ep{n3}.mp4")
    a = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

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
        if a.name_tpl:
            dst = out_dir / a.name_tpl.format(n3=f"{i:03d}", n2=f"{i:02d}", n=i)
        else:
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

        dur, codec, w, h, hdr = probe(src)
        if dur <= 0:
            print(f"[{i}/{len(files)}] [跳过] 读不出时长：{src.name}")
            fail += 1
            continue

        # 断点续传：输出已存在且时长对得上（±5s）就跳过，中断重跑不浪费
        if (not a.no_skip and not a.test_seconds and dst.exists()
                and abs(probe_duration(dst) - dur) <= 5):
            print(f"[{i}/{len(files)}] 跳过（已完成 {human(dst.stat().st_size)}）→ {dst.name}")
            skip += 1
            continue

        vidx, tracks = probe_streams(src)
        if a.list_audio:
            print(f"[{i}/{len(files)}] {src.name}")
            for t in tracks:
                print(f"   #{t['idx']}  {t['lang'] or '??':3s}  {t['codec']:6s} {t['ch']:9s} {t['title']}")
            continue

        pick = pick_audio(tracks, a.audio)
        aidx = pick["idx"] if pick else None
        if a.audio is not None and aidx != a.audio:
            print(f"   [警告] 音轨 #{a.audio} 不存在，已自动回退")
        sel = f"#{aidx} {pick['lang']} {pick['title'][:40]}" if pick else "无音轨（静音）"

        kbps = target_bitrate(dur, max_bytes)
        print(f"[{i}/{len(files)}] {src.name}  {w}x{h} {codec}  {dur // 60}分  → {kbps}k"
              f"{'  [HDR→SDR]' if hdr else ''}")
        print(f"   音轨 {len(tracks)} 条 → 选 {sel}")
        t0 = time.time()
        cmd = build_cmd(src, dst, kbps, a.height, a.cpu, a.test_seconds, vidx, aidx, hdr)
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            Path("_transcode_err.log").write_text(" ".join(cmd) + "\n\n" + (r.stderr or ""),
                                                  encoding="utf-8")
            print(f"   [失败] {r.stderr[-500:]}")
            print(f"   [诊断] 完整命令与错误已写入 {Path('_transcode_err.log').resolve()}")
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
