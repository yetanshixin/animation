#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 proxy-candidates/deploy-repo/ 推送到你新建的 GitHub 仓库。

用法：
    1) 先在 GitHub 网页建好一个仓库（公开即可），拿到名字
    2) python push_proxy.py <仓库名>
    例：python push_proxy.py anime-proxy-backup

复用主仓库 origin 里的 token，走 Git Data API，无需本地 git remote。
"""
import base64, json, os, re, subprocess, sys

IP = "140.82.112.6"
OWNER = "yetanshixin"


def sh(cmd):
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    return (r.stdout or "").strip(), r.returncode


def token():
    out, _ = sh(["git", "-C", MAIN_REPO, "remote", "get-url", "origin"])
    m = re.search(r"https://[^:]+:([^@]+)@github\.com", out)
    if not m:
        sys.exit("无法从主仓库 origin 解析 token")
    return m.group(1)


HERE = os.path.dirname(os.path.abspath(__file__))
MAIN_REPO = os.path.dirname(HERE)          # animation 仓库根
SRC = os.path.join(HERE, "deploy-repo")    # 要推送的目录

TOKEN = None


def api(method, path, body=None):
    url = f"https://api.github.com{path}"
    # --noproxy：本机环境变量里的代理(7897)可能已死，curl 走它会 SSL 失败(rc=35)
    base = ["curl", "-s", "-S", "--noproxy", "*", "--max-time", "120", "-X", method,
            "-H", f"Authorization: token {TOKEN}",
            "-H", "Accept: application/vnd.github+json",
            "-H", "User-Agent: anime-push"]
    tmp = None
    if body is not None:
        tmp = "_api_body.json"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f)
        base += ["-H", "Content-Type: application/json", "--data-binary", f"@{tmp}"]

    # 先试普通 DNS；失败再回退到硬编码 IP
    out, rc = sh(base + ["--", url])
    if rc in (35, 52, 56, 7):
        out, rc = sh(base + ["--resolve", f"api.github.com:443:{IP}", "--", url])
    if tmp and os.path.exists(tmp):
        os.remove(tmp)
    if rc != 0:
        sys.exit(f"curl 失败 rc={rc}: {out[:200]}")
    try:
        return json.loads(out)
    except Exception:
        sys.exit(f"响应非 JSON: {out[:200]}")


def collect_files(root):
    """返回相对路径 -> 内容 bytes"""
    files = {}
    for dirpath, _, names in os.walk(root):
        for n in names:
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, root).replace("\\", "/")
            with open(full, "rb") as f:
                files[rel] = f.read()
    return files


def main():
    global TOKEN
    if len(sys.argv) < 2:
        sys.exit("用法: python push_proxy.py <仓库名>")
    repo = sys.argv[1]
    TOKEN = token()

    if not os.path.isdir(SRC):
        sys.exit(f"找不到目录: {SRC}")

    # 确认仓库存在
    info = api("GET", f"/repos/{OWNER}/{repo}")
    if "full_name" not in info:
        sys.exit(f"仓库 {OWNER}/{repo} 不存在或无权限：{info.get('message')}")
    print(f"目标仓库: {info['full_name']}")

    files = collect_files(SRC)
    print(f"待上传 {len(files)} 个文件: {sorted(files)}")

    # 空仓库破冰：Git Data API 在全新空仓库上会 409，先用 Contents API 造第一个 commit
    if info.get("default_branch") is None or "empty" in json.dumps(
            api("GET", f"/repos/{OWNER}/{repo}/commits"), ensure_ascii=False).lower():
        print("[init] 仓库为空，先用 Contents API 创建初始提交破冰")
        seed = next((v for k, v in files.items() if k == "README.md"),
                    files.get("index.html", b"init"))
        r = api("PUT", f"/repos/{OWNER}/{repo}/contents/README.md",
                {"message": "init", "content": base64.b64encode(seed).decode()})
        if "commit" not in r:
            sys.exit(f"破冰失败: {json.dumps(r, ensure_ascii=False)[:300]}")
        print("[init] 初始提交完成")

    # 建 tree（全新仓库无 base_tree）
    entries = []
    for rel, data in files.items():
        blob = api("POST", f"/repos/{OWNER}/{repo}/git/blobs",
                   {"content": base64.b64encode(data).decode(), "encoding": "base64"})
        if "sha" not in blob:
            # 打印真实错误，便于诊断（401=token权限不足 / 404=仓库不存在 / 422=内容问题）
            sys.exit(f"创建 blob 失败（{rel}）：HTTP {blob.get('status','-')} {json.dumps(blob, ensure_ascii=False)[:300]}")
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"  [UP] {rel}")

    tree = api("POST", f"/repos/{OWNER}/{repo}/git/trees", {"tree": entries})
    commit = api("POST", f"/repos/{OWNER}/{repo}/git/commits",
                 {"message": "deploy: backup video proxy (netlify/deno/koyeb)", "tree": tree["sha"]})
    # 建/更新 main 分支
    ref = api("POST", f"/repos/{OWNER}/{repo}/git/refs",
              {"ref": "refs/heads/main", "sha": commit["sha"]})
    if "object" not in ref:   # 分支已存在则改 PATCH
        api("PATCH", f"/repos/{OWNER}/{repo}/git/refs/heads/main",
            {"sha": commit["sha"], "force": True})
    print(f"\n[OK] 已推送到 {OWNER}/{repo} 的 main 分支：{commit['sha'][:8]}")
    print(f"仓库地址: https://github.com/{OWNER}/{repo}")


if __name__ == "__main__":
    main()
