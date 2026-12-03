#!/usr/bin/env python3
"""Fail if the newest commit in a git repo is older than N days.

Used by the GitHub Actions watchdog (.github/workflows/backup-watchdog.yml):
the Mac pushes a backup every 3 days, so a commit older than 7 days means
the backup job stopped or the Mac is off. A failed run makes GitHub email
the user. Runs anywhere with git + Python 3, so any CI or cron can call it.

Usage: check_backup_fresh.py [--repo PATH] [--max-days N]
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--max-days", type=float, default=7)
    a = ap.parse_args()

    r = subprocess.run(["git", "-C", str(a.repo), "log", "-1", "--format=%ct %cI %s"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit(f"could not read the last commit: {r.stderr.strip()}")
    ts, iso, subject = r.stdout.strip().split(" ", 2)
    age = (time.time() - int(ts)) / 86400
    msg = f"last backup commit {iso} ({age:.1f} days ago): {subject}"
    if age > a.max_days:
        sys.exit(f"STALE: {msg}. Limit is {a.max_days:g} days. Check the Mac: "
                 "python3 scripts/jobs_status.py, ~/Library/Logs/assistant-backup.log")
    print(f"done: ok, {msg}")


if __name__ == "__main__":
    main()
