#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令入库：给一个源目录/文件 + 少量参数，自动完成
  元数据（豆瓣/Bangumi） → 封面 → 字幕（内封/外挂 ASS → VTT） → 转码/重封装 → 上传 → 数据文件 → 索引 → 总时长

用法示例
--------
TV 番（目录里 N 集视频）：
  python ingest.py --id k-on-s1 --title "轻音少女 第一季" --year 2009 \
      --src "D:/片子/轻音少女S1" --episodes 13 --genres 日常,音乐,校园 --studio 京都动画 \
      --cover "D:/封面/kon.jpg"

剧场版/单集：
  python ingest.py --id your-name-2016 --title "你的名字。" --year 2016 \
      --src "D:/片子/你的名字.mkv"

常见选项
--------
  --tag TAG             Release tag（默认 = --id）
  --file TPL            线上文件名模板（默认 <id>-ep{ep3}.mp4 / <id>.mp4）
  --height N            转码目标高度；默认 0 = 保持源分辨率
  --vcap N              视频码率上限 kbps；默认 1080p 3500 / 2160p 5000
  --episode-titles FILE 手动指定集名 JSON（{1: 标题}），不填自动查 Bangumi
  --subs-dir DIR        外挂字幕目录（ASS/SRT）；不填优先用内封字幕
  --sub-mode MODE       auto / embedded / folder / none（默认 auto）
  --cover-bgm           封面用 Bangumi 图
  --no-upload           只做元数据/封面/字幕/转码，不上传
  --no-transcode        跳过转码（假定输出已存在）

阶段可用 --stage 单独跑：meta / cover / subs / transcode / upload / data
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import transcode_any as T      # noqa: E402
import uploader as U           # noqa: E402
import meta_fetch as MF        # noqa: E402
from add_anime import make_cover, register_in_index  # noqa: E402

FF = T.FFMPEG
CNW = 0x08000000
BUDGET = int(1.80 * 1024 ** 3)
LIMIT = int(1.85 * 1024 ** 3)
ANIME_DIR = ROOT / "data" / "animes"
SUBS_DIR = ROOT / "assets" / "subs"
SUBS_INDEX = SUBS_DIR / "index.json"
DURATIONS = ROOT / "data" / "durations.js"
OUT_ROOT = ROOT / "_transcoded"
VIDEO_EXT = {".mkv", ".mp4", ".m2ts", ".ts", ".avi", ".mov", ".flv", ".webm"}


def log(msg, logfile=None):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    if logfile:
        with open(logfile, "a", encoding="utf-8") as f:
            f.write(line + "\n")


# ────────────────────────── 源文件收集 ──────────────────────────
def ep_num(p: Path):
    s = p.stem
    m = (re.search(r"[SsEe]\d{0,2}[Ee](\d{1,3})", s)
         or re.search(r"[EePp](\d{1,3})", s)
         or re.search(r"\[(\d{1,3})(?:v\d)?\]", s)
         or re.search(r"第\s*(\d{1,3})\s*[话集]", s))
    return int(m.group(1)) if m else None


def collect_episodes(src: Path):
    files = [p for p in (src.iterdir() if src.is_dir() else [src])
             if p.is_file() and p.suffix.lower() in VIDEO_EXT and not p.name.startswith(".")]
    numbered = [(ep_num(p), p) for p in files]
    if all(n is not None for n, _ in numbered) and len({n for n, _ in numbered}) == len(numbered):
        return [(n, p) for n, p in sorted(numbered)]
    files.sort(key=lambda p: p.name.lower())
    return [(i + 1, p) for i, p in enumerate(files)]


def scan_sub_tracks(path):
    """返回内封字幕轨 [(idx, codec, title)]"""
    out = subprocess.run([FF, "-hide_banner", "-i", str(path)],
                         capture_output=True, encoding="utf-8", errors="replace").stderr
    tracks, cur = [], None
    for line in out.splitlines():
        m = re.search(r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\(([^)]+)\))?: Subtitle: (\w+)", line)
        if m:
            cur = {"idx": int(m.group(1)), "codec": m.group(3), "lang": m.group(2) or "", "title": ""}
            tracks.append(cur)
            continue
        if line.strip().startswith("Stream #0:"):
            cur = None
        elif cur is not None:
            t = re.search(r"\btitle\s*:\s*(.+)", line)
            if t:
                cur["title"] = t.group(1).strip()
    return [(t["idx"], t["codec"], f'{t["title"]} {t["lang"]}'.strip()) for t in tracks
            if t["codec"] in ("ass", "ssa", "subrip", "srt", "text", "mov_text")]


def detect_kind(sample: Path):
    """返回 (kind, detail)。kind: mkv_ass / mkv_srt / mp4_annexb / hardsub / plain"""
    out = subprocess.run([FF, "-hide_banner", "-i", str(sample)],
                         capture_output=True, encoding="utf-8", errors="replace").stderr
    has_ass = bool(re.search(r"Subtitle: ass|Subtitle: ssa", out))
    has_srt = bool(re.search(r"Subtitle: subrip|Subtitle: srt", out))
    if sample.suffix.lower() == ".mkv":
        return ("mkv_ass", "内封 ASS 字幕") if has_ass else (
            ("mkv_srt", "内封 SRT 字幕") if has_srt else ("plain", "无字幕"))
    if sample.suffix.lower() == ".mp4":
        if is_annexb_mp4(sample):
            return "mp4_annexb", "Annex-B 封装 mp4（需抽流重编码）"
    return "plain", "普通视频（无内封字幕）"


def is_annexb_mp4(path: Path):
    """样本是否为 avcC 缺 SPS/PPS、样本自带 00 00 00 01 起始码的伪 mp4"""
    try:
        import struct
        data = path.read_bytes()

        def boxes(start, end):
            out, p = [], start
            while p + 8 <= end:
                size, typ = struct.unpack(">I4s", data[p:p + 8]); hdr = 8
                if size == 1:
                    size = struct.unpack(">Q", data[p + 8:p + 16])[0]; hdr = 16
                elif size == 0:
                    size = end - p
                if size < hdr:
                    break
                out.append((typ, p, p + size, hdr)); p += size
            return out
        top = boxes(0, len(data))
        moov = next((b for b in top if b[0] == b"moov"), None)
        if not moov:
            return False
        for t in boxes(moov[1] + moov[3], moov[2]):
            if t[0] != b"trak":
                continue
            mdia = next((c for c in boxes(t[1] + t[3], t[2]) if c[0] == b"mdia"), None)
            if not mdia:
                continue
            hdlr = next((c for c in boxes(mdia[1] + mdia[3], mdia[2]) if c[0] == b"hdlr"), None)
            if hdlr and data[hdlr[1] + hdlr[3] + 8:hdlr[1] + hdlr[3] + 12] == b"vide":
                minf = next((c for c in boxes(mdia[1] + mdia[3], mdia[2]) if c[0] == b"minf"), None)
                stbl = next((c for c in boxes(minf[1] + minf[3], minf[2]) if c[0] == b"stbl"), None)
                stco = next((c for c in boxes(stbl[1] + stbl[3], stbl[2]) if c[0] == b"stco"), None)
                if not stco:
                    return False
                first_off = struct.unpack(">I", data[stco[1] + stco[3] + 8:stco[1] + stco[3] + 12])[0]
                return data[first_off:first_off + 4] == b"\x00\x00\x00\x01"
        return False
    except Exception:
        return False


# ────────────────────────── 字幕 ──────────────────────────
def read_text_any(path: Path):
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def extract_embedded_ass(src: Path, sidx: int, dst: Path):
    r = subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                        "-map", f"0:{sidx}", "-c:s", "ass", "-f", "ass", str(dst)],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=CNW)
    return r.returncode == 0 and dst.exists()


def extract_embedded_srt(src: Path, sidx: int, dst: Path):
    r = subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                        "-map", f"0:{sidx}", "-c:s", "srt", "-f", "srt", str(dst)],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=CNW)
    return r.returncode == 0 and dst.exists()


def ass_time(s):
    m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)", s.strip())
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def srt_time(s):
    m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)", s.strip())
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000


def plain_text(raw):
    s = re.sub(r"\{[^}]*\}", "", raw)
    for k in (r"\N", r"\n", r"\h"):
        s = s.replace(k, "\n" if k != r"\h" else " ")
    return "\n".join(x.strip() for x in s.split("\n") if x.strip())


def vtt_time(t):
    ms = max(0, int(round(t * 1000)))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d}.{ms:03d}"


def is_song_style(style: str):
    s = style.strip().lower()
    # 只认 OP/ED/IN 等歌词样式；标题(Title)、招牌(Signs) 不算歌
    return bool(re.search(r"(^op|^ed|^in|\bop\b|\bed\b|insert|song|lyric)", s))


def classify_styles(styles):
    """把样式分成 中文正文 / 中文歌词 / 日文歌词；无法判断时全部视为中文正文"""
    cn_inline, cn_sep, jp_sep = set(), set(), set()
    for st in styles:
        low = st.strip().lower()
        # 日文歌词样式：含 jp/jap/jpn，或形如 OPJ / EDJ / INJ（歌词样式名直接后缀 J）
        is_jp = bool(re.search(r"(jp|jap|jpn|[a-z]j$)", low))
        song = is_song_style(st) or is_jp
        if is_jp:
            jp_sep.add(st)
        elif song:
            cn_sep.add(st)
        else:
            cn_inline.add(st)
    if not cn_inline and not cn_sep:
        cn_inline = set(styles)
    return cn_inline, cn_sep, jp_sep


def ass_to_cues(txt, cn_inline, cn_sep, jp_sep):
    cues, sep = [], {}
    for line in txt.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        p = line.split(",", 9)
        if len(p) < 10:
            continue
        st, en, style = ass_time(p[1]), ass_time(p[2]), p[3].strip()
        if en <= st:
            continue
        text = plain_text(p[9])
        if not text:
            continue
        if style in cn_inline:
            cues.append([st, en, text])
        elif style in cn_sep or style in jp_sep:
            key = (round(st, 2), round(en, 2))
            slot = sep.setdefault(key, {"cn": [], "jp": [], "t": (st, en)})
            (slot["cn"] if style in cn_sep else slot["jp"]).extend(
                x.strip() for x in text.split("\n") if x.strip())
    for slot in sep.values():
        lines = slot["cn"] + slot["jp"]
        if lines:
            cues.append([slot["t"][0], slot["t"][1], "\n".join(lines)])
    cues.sort(key=lambda c: (c[0], c[1]))
    out, seen = [], set()
    for st, en, text in cues:
        k = (round(st, 2), round(en, 2), text)
        if k in seen:
            continue
        seen.add(k)
        out.append((st, en, text))
    return out


def srt_to_cues(txt):
    blocks = re.split(r"\n\s*\n", txt.replace("\r\n", "\n"))
    out = []
    for b in blocks:
        lines = [x for x in b.split("\n") if x.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, _, c = lines[idx].partition("-->")
        text = "\n".join(lines[idx + 1:]).strip()
        if text:
            out.append((srt_time(a), srt_time(c), re.sub(r"<[^>]+>", "", text)))
    return out


def write_vtt(cues, dst: Path):
    parts = ["WEBVTT\n"]
    for st, en, text in cues:
        parts.append(f"{vtt_time(st)} --> {vtt_time(en)}\n{text}\n")
    dst.write_text("\n".join(parts) + "\n", encoding="utf-8")


def guess_label(text):
    try:
        from opencc import OpenCC
        trad = OpenCC("t2s").convert(text)
        diff = sum(1 for a, b in zip(text, trad) if a != b)
        if diff > len(text) * 0.02:
            return "繁體"
    except Exception:
        pass
    return "简体"


# ────────────────────────── 转码 ──────────────────────────
def extract_annexb_video(src: Path, dst: Path):
    import struct
    data = src.read_bytes()

    def boxes(start, end):
        out, p = [], start
        while p + 8 <= end:
            size, typ = struct.unpack(">I4s", data[p:p + 8]); hdr = 8
            if size == 1:
                size = struct.unpack(">Q", data[p + 8:p + 16])[0]; hdr = 16
            elif size == 0:
                size = end - p
            if size < hdr:
                break
            out.append((typ, p, p + size, hdr)); p += size
        return out

    def child(b, name):
        for c in boxes(b[1] + b[3], b[2]):
            if c[0] == name:
                return c
    top = boxes(0, len(data))
    moov = next(b for b in top if b[0] == b"moov")
    vt = None
    for t in boxes(moov[1] + moov[3], moov[2]):
        if t[0] != b"trak":
            continue
        mdia = child(t, b"mdia"); hdlr = child(mdia, b"hdlr")
        if data[hdlr[1] + hdlr[3] + 8:hdlr[1] + hdlr[3] + 12] == b"vide":
            vt = t
    mdia = child(vt, b"mdia"); minf = child(mdia, b"minf"); stbl = child(minf, b"stbl")
    kids = boxes(stbl[1] + stbl[3], stbl[2])
    payload = lambda b: data[b[1] + b[3]:b[2]]
    stsz = next(k for k in kids if k[0] == b"stsz"); buf = payload(stsz)
    ss, cnt = struct.unpack(">II", buf[4:12])
    sizes = list(struct.unpack(">" + "I" * cnt, buf[12:12 + 4 * cnt])) if ss == 0 else [ss] * cnt
    stco = next(k for k in kids if k[0] == b"stco"); buf = payload(stco)
    n = struct.unpack(">I", buf[4:8])[0]
    offs = list(struct.unpack(">" + "I" * n, buf[8:8 + 4 * n]))
    stsc = next(k for k in kids if k[0] == b"stsc"); buf = payload(stsc)
    sc = [struct.unpack(">III", buf[8 + i * 12:20 + i * 12])
          for i in range(struct.unpack(">I", buf[4:8])[0])]
    out = bytearray(); sp = 0
    for ci in range(n):
        spc = sc[0][1]
        for fc, s, _d in sc:
            if fc <= ci + 1: spc = s
            else: break
        pos = offs[ci]
        for _ in range(spc):
            out += data[pos:pos + sizes[sp]]; pos += sizes[sp]; sp += 1
    dst.write_bytes(bytes(out))


def target_kbps(dur, vcap):
    if dur <= 0:
        return 1500
    total = BUDGET * 8 / dur / 1000
    return max(600, int(min(vcap, total - 128)))


def pick_vcap(h, user_cap=None):
    if user_cap:
        return user_cap
    return 5000 if h > 1080 else 3500


def run_ffmpeg(cmd, watch_text=""):
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", creationflags=CNW)
    return r


def transcode_episode(src: Path, dst: Path, kind: str, vcap=None, height=0):
    dur, codec, w, h, hdr = T.probe(src)
    if dur <= 0:
        return "fail", "读不到时长"
    vidx, tracks = T.probe_streams(src)
    pick = T.pick_audio(tracks)
    aidx = pick["idx"] if pick else None
    kbps = target_kbps(dur, pick_vcap(h, vcap))
    tmp = dst.with_suffix(".part.mp4")
    raw = None
    try:
        if kind == "mp4_annexb":
            raw = OUT_ROOT / "_annexb" / (dst.stem + ".h264")
            raw.parent.mkdir(parents=True, exist_ok=True)
            extract_annexb_video(src, raw)
        if kind == "remux":
            cmd = [FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-map", f"0:{vidx}"]
            cmd += ["-map", f"0:{aidx}"] if aidx is not None else ["-an"]
            cmd += ["-sn", "-dn", "-map_chapters", "-1", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(tmp)]
        else:
            scale = f"scale=-2:{height}," if height else ""
            vf = scale + "format=yuv420p"
            cmd = [FF, "-y", "-hide_banner", "-loglevel", "error"]
            decode = ["-c:v", "hevc_cuvid"] if codec == "hevc" else (["-c:v", "h264_cuvid"] if codec == "h264" else [])
            if raw:
                cmd += decode + ["-framerate", "25", "-f", "h264", "-i", str(raw), "-i", str(src),
                                 "-map", "0:v:0"]
            else:
                cmd += decode + ["-i", str(src), "-map", f"0:{vidx}"]
            cmd += ["-map", f"1:{aidx}"] if raw else (["-map", f"0:{aidx}"] if aidx is not None else ["-an"])
            cmd += ["-sn", "-dn", "-map_chapters", "-1", "-vf", vf]
            cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                    "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
                    "-profile:v", "high", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                    "-movflags", "+faststart", str(tmp)]
        r = run_ffmpeg(cmd)
        if r.returncode != 0 and "-c:v" in cmd[:3]:
            # 硬件解码失败 → 去掉硬解重试
            cmd2 = [x for x in cmd if x not in ("hevc_cuvid", "h264_cuvid")]
            cmd2 = [x for i, x in enumerate(cmd2)
                    if not (x == "-c:v" and i + 1 < len(cmd2) and cmd2[i + 1] in ("hevc_cuvid", "h264_cuvid"))]
            r = run_ffmpeg(cmd2)
        if r.returncode != 0 or not tmp.exists():
            return "fail", (r.stderr or "")[-300:]
        size = tmp.stat().st_size
        if size > LIMIT:
            return "fail", f"输出 {size / 2**30:.2f}GB 超 1.85GB（请降低码率）"
        od = T.probe_duration(str(tmp))
        if dur and abs(od - dur) > 10:
            return "fail", f"时长差 {abs(od - dur):.0f}s"
        os.replace(tmp, dst)
        return "ok", f"{size / 2**20:.0f}MB {kbps}k {w}x{h}"
    finally:
        if raw and raw.exists():
            try:
                raw.unlink()
            except OSError:
                pass
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


# ────────────────────────── durations.js ──────────────────────────
def update_durations(anime_id, seconds):
    txt = DURATIONS.read_text(encoding="utf-8")
    pat = re.compile(r'^(\s*)"' + re.escape(anime_id) + r'":\s*\d+,\s*$', re.M)
    if pat.search(txt):
        txt = pat.sub(lambda m: f'{m.group(1)}"{anime_id}": {int(seconds)},', txt)
    else:
        txt = txt.replace("window.__ANIME_DURATIONS__ = {",
                          f'window.__ANIME_DURATIONS__ = {{\n  "{anime_id}": {int(seconds)},', 1)
    DURATIONS.write_text(txt, encoding="utf-8")


# ────────────────────────── 主流程 ──────────────────────────
def load_cfg_dir(anchor_id):
    return ROOT / "_ingest" / anchor_id


def cmd_ingest(a):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    src = Path(a.src)
    if not src.exists():
        sys.exit(f"[错误] 源不存在：{src}")
    cfg_dir = load_cfg_dir(a.id)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    logfile = cfg_dir / "run.log"
    state_path = cfg_dir / "state.json"
    plan_path = cfg_dir / "plan.json"

    eps = collect_episodes(src)
    sample = eps[0][1]
    kind, kind_desc = detect_kind(sample)
    log(f"源：{src} | {len(eps)} 集 | 识别：{kind}（{kind_desc}）", logfile)

    # 1) 元数据
    meta = MF.fetch_meta(a.title, a.year, "bgm" if a.cover_bgm else "douban")
    if a.episode_titles:
        eps_titles = {int(k): v for k, v in json.loads(Path(a.episode_titles).read_text(encoding="utf-8")).items()}
    else:
        eps_titles = {int(k): v for k, v in (meta.get("episodes") or {}).items()}
    ep_count = len(eps)
    missing = [i for i in range(1, ep_count + 1) if not str(eps_titles.get(i, "")).strip()]
    if missing:
        log(f"[提示] 缺 {len(missing)} 集集名，建议之后运行 fill_episode_titles.py --id {a.id}", logfile)

    genres = [g for g in re.split(r"[,，]", a.genres) if g.strip()] or meta.get("genres") or []
    data = {
        "id": a.id, "title": a.title,
        "titleRomaji": a.title_en or meta.get("bgm_name") or "",
        "year": a.year, "genres": genres, "status": a.status,
        "rating": a.rating if a.rating is not None else meta.get("rating"),
        "studio": a.studio or "",
        "summary": a.summary or (meta.get("summary") or "")[:170],
        "release": {"tag": a.tag or a.id, "file": a.file or (f"{a.id}-ep{{ep3}}.mp4" if ep_count > 1 else f"{a.id}.mp4")},
        "episodeCount": ep_count,
        "episodeTitles": {str(i): eps_titles.get(i, "") for i in range(1, ep_count + 1)},
    }

    # 2) 封面
    cover_img = None
    if a.cover:
        cover_img = Path(a.cover)
    elif meta.get("cover"):
        cover_img = cfg_dir / "cover_dl.jpg"
        if not cover_img.exists():
            try:
                import urllib.request as _u
                hdr = {**MF.UA_M, "Referer": "https://movie.douban.com/"}
                data_b = _u.urlopen(_u.Request(meta["cover"], headers=hdr), timeout=30).read()
                cover_img.write_bytes(data_b)
            except Exception as e:
                log(f"[警告] 封面下载失败：{e}", logfile)
                cover_img = None
    if cover_img and Path(cover_img).exists():
        make_cover(str(cover_img), a.id)
    else:
        log("[提示] 没有封面，使用占位图", logfile)

    # 3) 字幕
    sub_entries = {}
    subs_list = {} if a.sub_mode in ("auto", "embedded", "folder") else None
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    subs_idx = json.loads(SUBS_INDEX.read_text(encoding="utf-8")) if SUBS_INDEX.exists() else {}
    folder = Path(a.subs_dir) if a.subs_dir else None
    for ep, p in eps:
        stem = f"{a.id}-ep{ep:03d}"
        if sub_mode(a) == "none":
            break
        cues, label = None, "简体"
        # 外挂字幕优先
        if folder and folder.exists() and a.sub_mode in ("auto", "folder"):
            cand = [x for x in folder.glob("*")
                    if x.suffix.lower() in (".ass", ".ssa", ".srt") and ep_num(x) == ep]
            if not cand:
                cand = [x for x in folder.glob("*") if x.suffix.lower() in (".ass", ".ssa", ".srt") and x.stem == p.stem]
            if cand:
                txt = read_text_any(cand[0])
                if cand[0].suffix.lower() == ".srt":
                    cues = srt_to_cues(txt)
                else:
                    styles = set(re.findall(r"^Style:\s*([^,]+)", txt, re.M))
                    inline, csep, jsep = classify_styles(styles)
                    cues = ass_to_cues(txt, inline, csep, jsep)
                label = guess_label("".join(c[2] for c in cues[:50]))
        # 内封字幕
        if cues is None and a.sub_mode in ("auto", "embedded"):
            tracks = scan_sub_tracks(p)
            if tracks:
                sidx, codec, tname = tracks[0]
                tmp = cfg_dir / f"_sub_{ep}.ass"
                if codec in ("ass", "ssa") and extract_embedded_ass(p, sidx, tmp):
                    txt = read_text_any(tmp)
                    styles = set(re.findall(r"^Style:\s*([^,]+)", txt, re.M))
                    inline, csep, jsep = classify_styles(styles)
                    cues = ass_to_cues(txt, inline, csep, jsep)
                elif codec in ("subrip", "srt") and extract_embedded_srt(p, sidx, tmp):
                    cues = srt_to_cues(read_text_any(tmp))
                if cues is not None:
                    label = guess_label("".join(c[2] for c in cues[:50]))
                try:
                    tmp.unlink()
                except OSError:
                    pass
        if cues:
            fname = f"{stem}.vtt"
            write_vtt(cues, SUBS_DIR / fname)
            sub_entries[str(ep)] = [{"src": fname, "label": label, "lang": "zh"}]
    if sub_entries:
        subs_idx[a.id] = sub_entries
        SUBS_INDEX.write_text(json.dumps(subs_idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log(f"字幕：{len(sub_entries)} 集 VTT", logfile)
    else:
        log("字幕：无", logfile)

    # 4) 计划（转码参数）
    out_dir = OUT_ROOT / a.id
    out_dir.mkdir(parents=True, exist_ok=True)
    done_dir = out_dir / "_done"
    done_dir.mkdir(exist_ok=True)
    plan = {"anime": data, "kind": kind, "items": []}
    for ep, p in eps:
        name = data["release"]["file"].replace("{ep3}", f"{ep:03d}").replace("{ep2}", f"{ep:02d}").replace("{ep}", str(ep))
        plan["items"].append({"ep": ep, "name": name, "src": str(p), "out": str(out_dir / name)})
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"计划：{len(plan['items'])} 集 → {out_dir}", logfile)

    # 5) 转码
    if not a.no_transcode:
        workers = max(1, a.workers)
        lock = threading.Lock()
        results = {"ok": 0, "skip": 0, "fail": 0}
        tcap = a.vcap
        tkind = "remux" if kind == "plain" and src.is_file() and sample.suffix.lower() == ".mp4" else kind

        def work(it):
            dst = Path(it["out"])
            marker = done_dir / (it["name"] + ".ok")
            if marker.exists() and dst.exists():
                with lock: results["skip"] += 1
                return
            r, info = transcode_episode(Path(it["src"]), dst, tkind, tcap, a.height)
            with lock:
                results[r] = results.get(r, 0) + 1
                log(f"[TC-{r.upper()}] {it['name']} {info}", logfile)
            if r == "ok":
                marker.write_text(json.dumps({"size": dst.stat().st_size,
                                              "dur": T.probe_duration(str(dst))}), encoding="utf-8")

        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(work, plan["items"]))
        log(f"转码结束：{results}", logfile)
        if results.get("fail"):
            log("[提示] 有转码失败，修正后可重跑（已完成的会跳过）", logfile)

    # 6) 数据文件 + 索引
    code = f'''/* {data["title"]} —— {data["titleRomaji"]} ({data["year"]})
 * 封面按约定自动读取：assets/cover/{a.id}.jpg */
registerAnime({json.dumps(data, ensure_ascii=False, indent=2)});
'''
    (ANIME_DIR / f"{a.id}.js").write_text(code, encoding="utf-8")
    register_in_index(f"{a.id}.js")
    log("数据文件与索引已更新", logfile)

    # 7) 总时长
    total = 0
    for it in plan["items"]:
        marker = done_dir / (it["name"] + ".ok")
        if marker.exists():
            try:
                total += json.loads(marker.read_text(encoding="utf-8")).get("dur", 0)
            except Exception:
                pass
    if total:
        update_durations(a.id, total)
        log(f"总时长：{total / 60:.0f} 分钟 已写入 data/durations.js", logfile)

    # 8) 上传
    if not a.no_upload:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        rel_cache = {}
        items = [{"tag": data["release"]["tag"], "name": it["name"], "path": it["out"]}
                 for it in plan["items"] if Path(it["out"]).exists()]
        title, body = data["title"], f'{data["title"]}（H.264 MP4）'
        lock = threading.Lock()

        def up(it):
            ok = U.upload_one(it, title, body, state, rel_cache, state_path, logfile)
            if not ok:
                with lock:
                    log(f"[UP-FAIL] {it['name']}", logfile)

        with ThreadPoolExecutor(max_workers=max(1, a.up_workers)) as ex:
            list(ex.map(up, items))
    log("ingest 完成", logfile)


def sub_mode(a):
    return a.sub_mode


def main():
    ap = argparse.ArgumentParser(description="一条命令：元数据/封面/字幕/转码/上传/数据")
    ap.add_argument("--id", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--year", type=int)
    ap.add_argument("--title-en", default="")
    ap.add_argument("--src", required=True)
    ap.add_argument("--tag", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--genres", default="")
    ap.add_argument("--studio", default="")
    ap.add_argument("--rating", type=float)
    ap.add_argument("--summary", default="")
    ap.add_argument("--status", default="已完结")
    ap.add_argument("--cover", default="")
    ap.add_argument("--cover-bgm", action="store_true")
    ap.add_argument("--height", type=int, default=0)
    ap.add_argument("--vcap", type=int, default=0)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--up-workers", type=int, default=1)
    ap.add_argument("--subs-dir", default="")
    ap.add_argument("--sub-mode", choices=["auto", "embedded", "folder", "none"], default="auto")
    ap.add_argument("--episode-titles", default="")
    ap.add_argument("--no-transcode", action="store_true")
    ap.add_argument("--no-upload", action="store_true")
    a = ap.parse_args()
    cmd_ingest(a)


if __name__ == "__main__":
    main()
