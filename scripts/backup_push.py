#!/usr/bin/env python3
"""Back up the assistant folder to its private GitHub repo.

Commits every change (git add -A) after a gitleaks secret scan of the
staged changes (a hit blocks the commit), then pushes to origin. Each run
also updates .backup-heartbeat, so there is always a fresh commit for the
GitHub watchdog to see, even when nothing else changed.
Run by launchd every 3 days (com.example.assistant-backup via run_job.py).

Usage: backup_push.py [--repo PATH] [--dry-run]
"""
import argparse
import datetime as dt
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_REPO = Path(__file__).resolve().parent.parent


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed ({r.returncode}):\n{r.stderr.strip()}")
    return r.stdout.strip()


def scan_staged(repo):
    """Refuse to commit if gitleaks finds a secret in the staged changes.

    Unstages everything on a hit, so nothing is committed or pushed until the
    secret is removed (or marked a false positive in .gitleaksignore).
    """
    if not shutil.which("gitleaks"):
        git(repo, "reset", "-q")
        sys.exit("gitleaks not installed (brew install gitleaks); refusing to back up unscanned changes")
    r = subprocess.run(["gitleaks", "git", "--staged", "--redact", "--no-banner", "--no-color", "--verbose",
                        "--exit-code", "1", str(repo)], capture_output=True, text=True)
    if r.returncode == 0:
        return
    git(repo, "reset", "-q")
    if r.returncode == 1:
        sys.exit("SECRET FOUND, nothing committed or pushed. Remove it, or add the "
                 "fingerprint to .gitleaksignore if it is a false positive:\n" + r.stdout + r.stderr)
    sys.exit(f"gitleaks failed ({r.returncode}), nothing committed:\n{r.stderr.strip()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO, help="git repo to back up (default: assistant folder)")
    ap.add_argument("--dry-run", action="store_true", help="show what would be committed, change nothing")
    a = ap.parse_args()

    if not a.dry_run:
        # Heartbeat: every run commits, so the GitHub watchdog
        # (check_backup_fresh.py) only alarms when backups really stop,
        # not when the folder simply had no edits for a week.
        (a.repo / ".backup-heartbeat").write_text(dt.datetime.now().isoformat(timespec="seconds") + "\n")
    changes = git(a.repo, "status", "--porcelain").splitlines()
    if a.dry_run:
        print("\n".join(changes) or "no changes")
        print(f"done: dry run, {len(changes)} changed file(s)")
        return

    if changes:
        git(a.repo, "add", "-A")
        scan_staged(a.repo)
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        git(a.repo, "commit", "-q", "-m", f"backup: {stamp} ({len(changes)} files)")

    ahead = git(a.repo, "rev-list", "--count", "@{u}..HEAD", check=False) or "?"
    if ahead == "0":
        print("done: no changes, GitHub already up to date")
        return
    git(a.repo, "push", "-q", "origin", "HEAD")
    print(f"done: pushed {ahead} commit(s), {len(changes)} changed file(s)")


if __name__ == "__main__":
    main()
