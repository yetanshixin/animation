#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用监工：给一个批处理脚本起后台 run 进程并守护它（日志长时间无更新或进程退出 → 重启）。

用法：
  python watchdog.py <脚本名> [--done "已上传 38/38"] [--args "run --workers 2"] [--idle 3600]

例：
  python watchdog.py mob_batch --done "全部流程结束"
  python watchdog.py ingest  --done "ingest 完成"

脚本名写 ingest 时等价于 ingest.py 的 cmd_ingest（需要 _ingest/<id> 里保存的 args）。
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import uploader as U  # noqa: E402


def resolve(name: str):
    """返回 (脚本文件, 默认参数, 日志文件名)"""
    n = name.strip()
    if n in ("ingest", "ingest.py"):
        # ingest 需要一个 id：从 _ingest 目录里挑最近修改的
        base = ROOT / "_ingest"
        cands = [d for d in base.iterdir() if d.is_dir()] if base.exists() else []
        if not cands:
            sys.exit("没有找到 _ingest/<id>，先跑一次 ingest.py 再开监工")
        latest = max(cands, key=lambda d: d.stat().st_mtime)
        args_file = latest / "args.txt"
        argv = args_file.read_text(encoding="utf-8").split() if args_file.exists() else []
        return ("ingest.py", argv, f"_ingest/{latest.name}/run.log")
    script = n if n.endswith(".py") else n + ".py"
    stem = script[:-3].replace("_batch", "")
    return (script, ["run", "--workers", "2"], f"_{stem}_run.log")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("--done", default="全部流程结束")
    ap.add_argument("--args", default="")
    ap.add_argument("--idle", type=int, default=3600)
    a = ap.parse_args()

    script, argv, log_name = resolve(a.script)
    if a.args:
        argv = a.args.split()
    U.watchdog(a.script, log_name=log_name, done_pattern=a.done,
               idle_seconds=a.idle, args=argv)


if __name__ == "__main__":
    main()
