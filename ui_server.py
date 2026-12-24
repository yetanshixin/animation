#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""番剧上传图形界面（本地 Web UI）。

用法：
  python ui_server.py            # 启动并自动打开浏览器 http://127.0.0.1:8787
  python ui_server.py --port 8787 --no-open

功能：
  - 填片名/年份 → 自动查豆瓣/Bangumi 元数据与集名/封面
  - 选片源目录 → 自动识别集数、内封字幕类型
  - 可选参数（id/tag/文件名模板/分辨率/码率/字幕/封面）
  - 提交后在后台运行 ingest.py，页面实时显示日志与进度
  - 可列出 / 打开最近任务、停止运行中的任务
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import uploader as U  # noqa: E402
import ingest as I    # noqa: E402
import meta_fetch as MF  # noqa: E402

APP_ID = "yetan-anime-upload-ui"
STATE_FILE = ROOT / "_ui_state.json"
PROC_PREFIX = "[ui]"  # 写进命令行标记，方便查找进程

_lock = threading.Lock()


# ────────────────────────── 状态 ──────────────────────────
def load_state():
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"current": None, "last": None}


def save_state(st):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE_FILE)


# ────────────────────────── 路径检查 ──────────────────────────
def check_src(src: str):
    p = Path(src.strip().strip('"'))
    if not src.strip():
        return {"ok": False, "error": "请填写片源路径"}
    if not p.exists():
        return {"ok": False, "error": f"路径不存在：{p}"}
    if not p.is_dir() and p.suffix.lower() not in I.VIDEO_EXT:
        return {"ok": False, "error": f"不是视频文件或目录：{p.name}"}
    try:
        eps = I.collect_episodes(p)
    except Exception as e:
        return {"ok": False, "error": f"扫描失败：{e}"}
    if not eps:
        return {"ok": False, "error": "目录里没有找到视频文件"}
    kind, desc = I.detect_kind(eps[0][1])
    sample = eps[0][1]
    subs = []
    if sample.suffix.lower() == ".mkv":
        try:
            subs = I.scan_sub_tracks(sample)
        except Exception:
            pass
    return {
        "ok": True,
        "count": len(eps),
        "kind": kind,
        "kindDesc": desc,
        "subTracks": [{"idx": s[0], "codec": s[1], "title": s[2]} for s in subs[:6]],
        "first": sample.name,
        "epRange": [eps[0][0], eps[-1][0]],
    }


def suggest_id(title: str, year):
    # 从英文名/标题生成一个安全的 id 默认值；用户可修改
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    if not slug:
        slug = "anime"
    if year:
        slug = f"{slug}-{year}"
    return slug


def query_meta(title: str, year, cover_pref: str = "douban"):
    year_i = int(year) if str(year).strip().isdigit() else None
    meta = MF.fetch_meta(title.strip(), year_i, cover_pref or "douban")
    return meta


def state_of(job):
    """给前端看的任务进度：log 尾部 + ingest 目录里的完成情况。"""
    if not job:
        return {"running": False, "log": "", "done": 0, "total": 0, "uploaded": 0, "phase": ""}
    aid = job.get("id", "")
    logp = ROOT / "_ingest" / aid / "run.log"
    txt = logp.read_text(encoding="utf-8", errors="replace") if logp.exists() else ""
    lines = [l for l in txt.splitlines() if l.strip()]
    log_tail = "\n".join(lines[-80:])
    total = int(job.get("count") or 0)
    done = uploaded = 0
    if aid:
        d = ROOT / "_transcoded" / aid / "_done"
        if d.exists():
            done = len(list(d.glob("*.ok")))
        st = ROOT / "_ingest" / aid / "state.json"
        if st.exists():
            try:
                uploaded = len(json.loads(st.read_text(encoding="utf-8")))
            except Exception:
                pass
    phase = ""
    for l in reversed(lines[-20:]):
        if "[UP-" in l or "上传" in l:
            phase = "上传"
            break
        if "[TC-" in l or "转码" in l:
            phase = "转码"
            break
    running = bool(U._pids("ingest.py"))
    finished = any("ingest 完成" in l for l in lines[-5:])
    return {
        "running": running and not finished,
        "finished": finished,
        "log": log_tail,
        "done": done,
        "total": total,
        "uploaded": uploaded,
        "phase": phase,
        "id": aid,
        "title": job.get("title", ""),
        "startedAt": job.get("startedAt", 0),
    }


def ps_running_ingest():
    return U._pids("ingest.py")


# ────────────────────────── HTTP ──────────────────────────
HTML_PATH = ROOT / "upload-ui.html"


class Handler(BaseHTTPRequestHandler):
    server_version = "AnimeUploadUI/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            if HTML_PATH.exists():
                self._send(200, HTML_PATH.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(500, "upload-ui.html 不存在", "text/plain; charset=utf-8")
            return
        if path == "/api/state":
            st = load_state()
            cur = st.get("current")
            info = state_of(cur) if cur else state_of(st.get("last"))
            info["hasCurrent"] = bool(cur)
            self._json(info)
            return
        if path == "/api/browse":
            q = urllib.parse.parse_qs(url.query)
            raw = (q.get("path") or [""])[0].strip().strip('"')
            candidates = []
            if not raw:
                for d in (Path.home() / "Downloads", Path("D:/download"), Path("H:/"), Path("D:/"), Path("E:/")):
                    if d.exists():
                        candidates.append(str(d))
            else:
                p = Path(raw)
                if p.is_file():
                    p = p.parent
                if p.exists():
                    for c in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                        if c.is_dir() or c.suffix.lower() in I.VIDEO_EXT:
                            candidates.append(str(c))
                        if len(candidates) >= 300:
                            break
            self._json({"candidates": candidates})
            return
        self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        try:
            if path == "/api/check_src":
                b = self._body()
                self._json(check_src(b.get("src", "")))
                return
            if path == "/api/meta":
                b = self._body()
                title = (b.get("title") or "").strip()
                if not title:
                    self._json({"ok": False, "error": "请先填写片名"})
                    return
                meta = query_meta(title, b.get("year") or 0, b.get("coverPref") or "douban")
                meta["ok"] = True
                self._json(meta)
                return
            if path == "/api/start":
                b = self._body()
                self._start(b)
                return
            if path == "/api/stop":
                pids = ps_running_ingest()
                for pid in pids:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                                   capture_output=True, creationflags=0x08000000)
                with _lock:
                    st = load_state()
                    if st.get("current"):
                        cur = st["current"]
                        cur["stopped"] = True
                        st["last"] = cur
                        st["current"] = None
                        save_state(st)
                self._json({"ok": True, "killed": pids})
                return
            if path == "/api/reset":
                with _lock:
                    st = load_state()
                    if not ps_running_ingest():
                        st["current"] = None
                        save_state(st)
                self._json({"ok": True})
                return
        except Exception as e:
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)
            return
        self._send(404, "not found", "text/plain; charset=utf-8")

    # ── 启动任务 ──
    def _start(self, b):
        src = (b.get("src") or "").strip().strip('"')
        title = (b.get("title") or "").strip()
        aid = (b.get("id") or "").strip()
        if not src:
            self._json({"ok": False, "error": "请填写片源路径"})
            return
        if not title:
            self._json({"ok": False, "error": "请填写片名"})
            return
        if not aid:
            self._json({"ok": False, "error": "请填写 id（小写字母/数字/连字符）"})
            return
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", aid):
            self._json({"ok": False, "error": "id 只能用小写字母、数字、连字符，且以字母数字开头"})
            return
        if (ROOT / "data" / "animes" / f"{aid}.js").exists():
            self._json({"ok": False, "error": f"数据文件已存在：{aid}.js（如需重跑请换 id，或先确认要覆盖）"})
            return
        if ps_running_ingest():
            self._json({"ok": False, "error": "已有任务在运行中，请等待完成或先停止"})
            return
        chk = check_src(src)
        if not chk.get("ok"):
            self._json({"ok": False, "error": chk.get("error")})
            return

        argv = [sys.executable, "-X", "utf8", str(ROOT / "ingest.py"),
                "--id", aid, "--title", title, "--src", src,
                "--workers", str(int(b.get("workers") or 2)),
                "--up-workers", str(int(b.get("upWorkers") or 1))]
        if b.get("year"):
            argv += ["--year", str(int(b["year"]))]
        if (b.get("titleEn") or "").strip():
            argv += ["--title-en", b["titleEn"].strip()]
        if (b.get("tag") or "").strip():
            argv += ["--tag", b["tag"].strip()]
        if (b.get("fileTpl") or "").strip():
            argv += ["--file", b["fileTpl"].strip()]
        if (b.get("genres") or "").strip():
            argv += ["--genres", b["genres"].strip()]
        if (b.get("studio") or "").strip():
            argv += ["--studio", b["studio"].strip()]
        if (b.get("summary") or "").strip():
            argv += ["--summary", b["summary"].strip()]
        if b.get("rating"):
            argv += ["--rating", str(float(b["rating"]))]
        if (b.get("status") or "").strip():
            argv += ["--status", b["status"].strip()]
        if (b.get("cover") or "").strip():
            argv += ["--cover", b["cover"].strip()]
        if b.get("coverBgm"):
            argv += ["--cover-bgm"]
        if b.get("height"):
            argv += ["--height", str(int(b["height"]))]
        if b.get("vcap"):
            argv += ["--vcap", str(int(b["vcap"]))]
        if (b.get("subsDir") or "").strip():
            argv += ["--subs-dir", b["subsDir"].strip()]
        if (b.get("subMode") or "").strip():
            argv += ["--sub-mode", b["subMode"].strip()]
        if (b.get("episodeTitles") or "").strip():
            argv += ["--episode-titles", b["episodeTitles"].strip()]
        if b.get("noUpload"):
            argv += ["--no-upload"]
        if b.get("noTranscode"):
            argv += ["--no-transcode"]

        cfg = ROOT / "_ingest" / aid
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "args.txt").write_text(" ".join(f'"{x}"' if " " in x else x for x in argv[4:]),
                                      encoding="utf-8")
        # 清旧日志，方便看本次
        try:
            (cfg / "run.log").write_text("", encoding="utf-8")
        except Exception:
            pass

        logp = ROOT / "_ui_run.log"
        subprocess.Popen(argv, cwd=str(ROOT), stdout=open(logp, "a", encoding="utf-8"),
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=0x08000000 | 0x00000200, close_fds=True)
        with _lock:
            st = load_state()
            job = {
                "id": aid, "title": title, "src": src,
                "count": chk.get("count", 0),
                "startedAt": int(time.time() * 1000),
            }
            st["current"] = job
            save_state(st)
        self._json({"ok": True, "id": aid, "count": chk.get("count", 0)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    url = f"http://{a.host}:{a.port}/"
    print(f"上传界面已启动：{url}  （Ctrl+C 停止）", flush=True)
    if not a.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
