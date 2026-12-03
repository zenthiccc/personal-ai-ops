#!/usr/bin/env python3
"""Publish a cleaned copy of this system to a public GitHub repo (the portfolio showcase).

Builds the copy from an allowlist, never from the whole folder:
1. Copies the files that showcase/showcase.json lists (code, skills, hooks, launchd plists, the
   system map) from each source folder, plus everything in showcase/public/ (README, example
   memory/tasks/notes, CI). Memory, tasks, notes, job applications and logs are never listed.
2. Rewrites personal details with the "replace" rules (public ones in showcase.json, private ones
   such as names and hostnames in showcase/private.json, which is never published).
3. Refuses to publish if anything private is left: the "forbid" terms and patterns, the live
   phone-push topic and viewer token from job-notify/config.json, and a gitleaks scan.
4. Mirrors the result into its own git repo (its own history, separate from the private backup),
   commits only when something changed, and pushes.

Usage: publish_showcase.py [--dry-run] [--out DIR] [--no-push]
  --dry-run   build and check only, print the file list; touches no repo
  --out DIR   build and check into DIR only (to look at it before publishing); touches no repo
  --no-push   commit in the local showcase repo but don't push

Run weekly by launchd (com.example.showcase-sync, Sat 23:30, via run_job.py). Standard library + gitleaks.
"""
import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "showcase" / "showcase.json"
PRIVATE = ROOT / "showcase" / "private.json"
NOTIFY_CONFIG = Path.home() / "Library/Application Support/job-notify/config.json"


def load_config():
    cfg = json.loads(CONFIG.read_text())
    priv = json.loads(PRIVATE.read_text()) if PRIVATE.exists() else {}
    cfg["replace"] = priv.get("replace", []) + cfg.get("replace", [])  # private (specific) rules first
    forbid = list(priv.get("forbid", []))
    if NOTIFY_CONFIG.exists():  # live secrets: the ntfy topic and the viewer's URL token
        n = json.loads(NOTIFY_CONFIG.read_text())
        forbid += [str(n[k]) for k in ("ntfy_topic", "token") if n.get(k)]
    cfg["forbid_terms"] = [t for t in forbid if t]
    return cfg


def expand(p):
    return Path(os.path.expanduser(p))


def matches(rel, patterns):
    return any(fnmatch.fnmatch(rel, p) or rel.startswith(p.rstrip("/") + "/") for p in patterns)


def collect(cfg):
    """Yield (source_path, published_relative_path) for every allowlisted file."""
    for src in cfg["sources"]:
        base, dest = expand(src["from"]), src.get("to", "")
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(base).as_posix()
            if not matches(rel, src["include"]) or matches(rel, src.get("exclude", []) + cfg["always_exclude"]):
                continue
            yield path, f"{dest}/{rel}" if dest else rel


def redact(text, rules):
    for pattern, repl in rules:
        text = re.sub(pattern, repl, text)
    return text


def build(cfg, out):
    rules = cfg["replace"]
    count = 0
    for src, rel in collect(cfg):
        target = out / redact(rel, rules)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        try:
            target.write_text(redact(data.decode("utf-8"), rules))
        except UnicodeDecodeError:
            target.write_bytes(data)  # images: copied as is, still scanned by gitleaks
        shutil.copymode(src, target)
        count += 1
    return count


def check(cfg, out):
    """Return a list of problems. Never prints the private term itself (the summary line can end
    up in a phone push), only its number in the forbid list."""
    problems = []
    terms = [(i, re.compile(re.escape(t), re.I)) for i, t in enumerate(cfg["forbid_terms"], 1)]
    patterns = [(p, re.compile(p)) for p in cfg.get("forbid_patterns", [])]
    allow = [re.compile(a) for a in cfg.get("allow_patterns", [])]
    for f in sorted(out.rglob("*")):
        if not f.is_file() or ".git" in f.relative_to(out).parts:
            continue
        try:
            lines = f.read_text().splitlines()
        except UnicodeDecodeError:
            continue
        rel = f.relative_to(out)
        for n, line in enumerate(lines, 1):
            for i, rx in terms:
                if rx.search(line):
                    problems.append(f"{rel}:{n}: private term #{i}")
            for p, rx in patterns:
                for m in rx.finditer(line):
                    if not any(a.search(m.group(0)) for a in allow):
                        problems.append(f"{rel}:{n}: matches forbid pattern {p}")
    if not shutil.which("gitleaks"):
        problems.append("gitleaks not installed (brew install gitleaks); refusing to publish unscanned files")
    else:
        r = subprocess.run(["gitleaks", "dir", "--redact", "--no-banner", "--no-color", "--exit-code", "1", str(out)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            problems.append(f"gitleaks found a possible secret (exit {r.returncode}): run "
                            f"'publish_showcase.py --out /tmp/x' and 'gitleaks dir -v /tmp/x' to see it")
    return problems


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed ({r.returncode}):\n{r.stderr.strip()}")
    return r.stdout.strip()


def sync_repo(cfg, built, push):
    repo = expand(cfg["repo_dir"])
    if not (repo / ".git").exists():
        repo.mkdir(parents=True, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "remote", "add", "origin", cfg["remote"])
    for child in repo.iterdir():  # mirror: drop what the build no longer has
        if child.name != ".git":
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
    shutil.copytree(built, repo, dirs_exist_ok=True)
    git(repo, "add", "-A")
    changed = git(repo, "diff", "--cached", "--name-only").splitlines()
    if changed:
        stamp = dt.date.today().isoformat()
        git(repo, "commit", "-q", "-m", f"sync: {stamp} ({len(changed)} files)")
    if not push:
        return f"done: committed {len(changed)} changed file(s) locally, not pushed"
    has_upstream = git(repo, "rev-parse", "--abbrev-ref", "@{u}", check=False)
    ahead = git(repo, "rev-list", "--count", "@{u}..HEAD", check=False) if has_upstream else "new"
    if ahead == "0":
        return "done: no changes, public repo already up to date"
    git(repo, "push", "-q", "-u", "origin", "main")
    return f"done: pushed {len(changed)} changed file(s) to {cfg['remote'].removesuffix('.git')}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()

    cfg = load_config()
    if a.out:
        if a.out.exists():
            shutil.rmtree(a.out)
        out = a.out
        out.mkdir(parents=True)
    else:
        out = Path(tempfile.mkdtemp(prefix="showcase-"))
    try:
        n = build(cfg, out)
        problems = check(cfg, out)
        if a.dry_run or a.out:
            for f in sorted(out.rglob("*")):
                if f.is_file():
                    print(f.relative_to(out))
        if problems:
            print("\n".join(problems))
            sys.exit(f"BLOCKED: {len(problems)} privacy problem(s) in the showcase copy, nothing published")
        if a.dry_run or a.out:
            print(f"done: dry run, {n} files would be published, privacy check passed")
            return
        print(sync_repo(cfg, out, push=not a.no_push))
    finally:
        if not a.out:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    main()
