#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公共上传模块：GitHub Releases 的建 Release / 列资产 / 直连 IP 上传 / 校验 / 断点续传 / 后台 watchdog。

任何批处理脚本只要：
    from uploader import upload_one, api_retry, list_assets, ensure_release
就能复用（不再复制粘贴一大段）。也提供 CLI：

  python uploader.py assets <tag>                 # 列出某 Release 的资产
  python uploader.py verify <tag>                 # 校验资产数量与 state
  python uploader.py watchdog <脚本名> [--pattern ...]   # 通用监工（日志 1h 无更新重启）
"""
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
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import release_upload as RU  # noqa: E402

CNW = 0x08000000
FLAGS = 0x08000000 | 0x00000200
_state_lock = threading.Lock()


def log(msg, logfile=None):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    if logfile:
        try:
            with open(logfile, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


# ────────────────────────── GitHub API ──────────────────────────
def api_retry(method, path, body=None, tries=40, sleep=2.5, logfile=None):
    for i in range(tries):
        try:
            st, res = RU.api(method, path, body)
            if isinstance(st, int) and st != 0:
                return st, res
        except Exception as e:
            if i % 5 == 0:
                log(f"  [API] {type(e).__name__} retry {i + 1}", logfile)
        time.sleep(sleep)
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


def ensure_release(tag, title, body, rel_cache, logfile=None):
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
        log(f"[REL] 新建 {tag} id={rel.get('id')}", logfile)
    rel_cache[tag] = rel
    return rel


# ────────────────────────── 上传 ──────────────────────────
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
                raise TimeoutError(f"上传太慢 {sent / 2**20:.0f}/{size / 2**20:.0f}MB")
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


def upload_one(item, title, body, state, rel_cache, state_path=None, logfile=None,
               retries=7, verify=True):
    """上传一个文件并断点续传记录。

    item 至少包含: tag, name, 以及 path（或 file 字段）指向本地文件。
    state / state_path 用 { "tag/name": {"size": N} } 记录已完成。
    返回 True/False。
    """
    tag, name = item["tag"], item["name"]
    key = f"{tag}/{name}"
    f = Path(item.get("path") or item.get("file"))
    if not f.exists():
        return False
    local_size = f.stat().st_size
    if state.get(key, {}).get("size") == local_size:
        return True
    rel = ensure_release(tag, title, body, rel_cache, logfile)
    assets = list_assets(rel["id"])
    for a in assets:
        if a.get("state") != "uploaded":
            log(f"清理未完成资产 {a['name']} state={a.get('state')}", logfile)
            api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
    assets = list_assets(rel["id"])
    old = [a for a in assets if a["name"] == name]
    if old and any(a.get("size") == local_size and a.get("state") == "uploaded" for a in old):
        _mark(state, key, local_size, state_path)
        log(f"[UP-OK] {key} 已存在同大小资产", logfile)
        return True
    for a in old:
        log(f"[DEL] {key} 旧资产 {a.get('size', 0) / 2**20:.0f}MB", logfile)
        api_retry("DELETE", f"/repos/{RU.OWNER}/{RU.REPO}/releases/assets/{a['id']}")
    if old:
        time.sleep(2)
    upload_path = re.sub(r"^https://[^/]+", "", rel["upload_url"].split("{")[0])
    for attempt in range(1, retries + 1):
        try:
            code, resp = raw_upload(upload_path, str(f), name)
        except Exception as e:
            log(f"[UP-WARN] {name} {type(e).__name__}: {e} 重试 {attempt}/{retries}", logfile)
            time.sleep(5)
            continue
        if code < 300:
            break
        log(f"[UP-WARN] {name} HTTP {code}: {resp[:120]} 重试 {attempt}/{retries}", logfile)
        time.sleep(5)
    else:
        log(f"[UP-FAIL] {name}", logfile)
        return False
    if not verify:
        _mark(state, key, local_size, state_path)
        log(f"[UP-OK] {tag}/{name} {local_size / 2**20:.0f}MB", logfile)
        return True
    assets = list_assets(rel["id"])
    hit = [a for a in assets if a["name"] == name and a.get("state") == "uploaded"]
    if hit and hit[0].get("size") == local_size:
        _mark(state, key, local_size, state_path)
        log(f"[UP-OK] {tag}/{name} {local_size / 2**20:.0f}MB", logfile)
        return True
    log(f"[UP-FAIL] {name} 校验不通过 hit={[a.get('size') for a in hit]}", logfile)
    return False


def _mark(state, key, size, state_path):
    with _state_lock:
        state[key] = {"size": size}
        if state_path:
            Path(state_path).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def upload_all(items, titles_by_tag, state_path, logfile=None, workers=1):
    """顺序上传一批文件（workers>1 时并发上传但每个 Release 内保持顺序）。"""
    state = json.loads(Path(state_path).read_text(encoding="utf-8")) if Path(state_path).exists() else {}
    rel_cache = {}
    ok = fail = 0
    for it in items:
        title, body = titles_by_tag[it["tag"]]
        if upload_one(it, title, body, state, rel_cache, state_path, logfile):
            ok += 1
        else:
            fail += 1
    return ok, fail


# ────────────────────────── 校验 / 监工 ──────────────────────────
def verify_release(tag, expected=None):
    st, rel = api_retry("GET", f"/repos/{RU.OWNER}/{RU.REPO}/releases/tags/{tag}")
    if st != 200:
        return {"tag": tag, "error": st}
    assets = list_assets(rel["id"])
    up = [a for a in assets if a.get("state") == "uploaded"]
    return {
        "tag": tag,
        "count": len(up),
        "total": len(assets),
        "expected": expected,
        "ok": (expected is None and all(a.get("state") == "uploaded" for a in assets))
              or (expected is not None and len(up) == expected and len(assets) == expected),
        "size": sum(a.get("size", 0) for a in up),
    }


def _pids(match):
    cmd = ["powershell", "-NoProfile", "-Command",
           "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | ForEach-Object { $_.ProcessId.ToString() + '|' + $_.CommandLine }"]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         creationflags=CNW).stdout
    res = []
    for line in out.splitlines():
        if match in line:
            try:
                res.append(int(line.partition("|")[0].strip()))
            except ValueError:
                pass
    return res


def watchdog(script, log_name=None, done_pattern="全部流程结束", idle_seconds=3600,
             args=None, poll=30):
    """通用监工：script 跑 run；日志 idle_seconds 无更新或进程退出且未见完成标记 → 重启。

    例：python uploader.py watchdog mob_batch --done '已上传 38/38'
    """
    logp = Path(log_name) if log_name else ROOT / f"_{script.replace('_batch', '').replace('.py', '')}_run.log"
    if not logp.is_absolute():
        logp = ROOT / logp
    wd = logp.parent / logp.name.replace("_run.log", "_wd.log")
    tail_args = args or ["run", "--workers", "2"]

    def wlog(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with open(wd, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    script_file = script if script.endswith(".py") else script + ".py"

    def spawn():
        fh = open(logp.parent / logp.name.replace("_run.log", "_runner.log"), "a", encoding="utf-8")
        subprocess.Popen([sys.executable, "-X", "utf8", script_file] + tail_args,
                         cwd=str(ROOT), stdout=fh, stderr=fh, stdin=subprocess.DEVNULL,
                         creationflags=FLAGS, close_fds=True)

    wlog(f"watchdog start: {script}")
    spawn()
    while True:
        time.sleep(poll)
        try:
            txt = logp.read_text(encoding="utf-8", errors="replace")
        except Exception:
            txt = ""
        if done_pattern and done_pattern in txt:
            wlog("全部完成，watchdog 退出")
            return
        p = _pids(script_file)
        if p:
            try:
                age = time.time() - logp.stat().st_mtime
            except Exception:
                age = 0
            if age > idle_seconds:
                wlog(f"日志 {age:.0f}s 未更新，杀掉重启 {p}")
                for pid in p:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=CNW)
                time.sleep(3)
                spawn()
                wlog("已重启")
        else:
            wlog("进程不在且未完成，重启")
            spawn()


def cmd_main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    what = argv[1]
    if what == "assets" and len(argv) >= 3:
        r = verify_release(argv[2])
        print(json.dumps(r, ensure_ascii=False))
    elif what == "verify":
        tags = argv[2:]
        for t in tags:
            r = verify_release(t)
            print(f"{t}: {r.get('count')}/{r.get('total')} uploaded, "
                  f"{r.get('size', 0) / 2**30:.1f}GB{' OK' if r.get('ok') else ''}")
    elif what == "watchdog" and len(argv) >= 3:
        script = argv[2]
        done = "全部流程结束"
        if "--done" in argv:
            done = argv[argv.index("--done") + 1]
        watchdog(script, done_pattern=done)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    cmd_main(sys.argv)
