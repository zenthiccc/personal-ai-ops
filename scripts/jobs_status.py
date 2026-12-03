#!/usr/bin/env python3
"""Health check for every scheduled launchd job (com.example.*): did it run, did it work?

Usage:
    jobs_status.py            table + list of problems (exit 1 if any problem)
    jobs_status.py --json     machine-readable
    jobs_status.py --brief    one line per job (for phone pushes / weekly review)

For each ~/Library/LaunchAgents/com.example.*.plist it checks:
- loaded in launchd, current state, last exit code (launchctl print)
- last run recorded by run_job.py (~/Library/Application Support/job-notify/state/<slug>.json)
- missed run: the last scheduled time (StartCalendarInterval) passed > 30 min ago with no run since
  (for run_job.py --every-days N jobs: only a scheduled time N+ days after the last run counts)
- stuck: running for > 30 min (often an on-screen macOS privacy "Allow" prompt)
- errors in the tail of its log (Traceback, exit 78, Operation not permitted, FAILED, ...)
- known setup mistakes: /opt/homebrew/bin/python3 (removed by brew upgrades), scripts or logs in /tmp,
  scheduled job not wrapped in run_job.py (no notifications)
Also: phone pushes waiting in the outbox, and whether the job viewer (KeepAlive) is up.
Standard library only. Read-only: changes nothing.
"""
import argparse
import datetime as dt
import json
import plistlib
import re
import subprocess
import sys
from pathlib import Path

AGENTS = Path.home() / "Library" / "LaunchAgents"
APP_DIR = Path.home() / "Library" / "Application Support" / "job-notify"
GRACE = dt.timedelta(minutes=30)
ERR = re.compile(r"Traceback|Error:|exit 78|Operation not permitted|FAILED|No such file or directory|"
                 r"Permission denied|could not start", re.I)
BAD_PY = "/opt/homebrew/bin/python3"


def launchctl(label):
    """Return {'loaded', 'state', 'pid', 'last_exit', 'runs'} from launchctl print."""
    import os
    r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True)
    if r.returncode != 0:
        return {"loaded": False}
    out = r.stdout
    get = lambda k: (m.group(1).strip() if (m := re.search(rf"^\s*{k} = (.+)$", out, re.M)) else "")
    return {"loaded": True, "state": get("state"), "pid": get("pid"),
            "last_exit": get("last exit code"), "runs": get("runs")}


def last_scheduled(cal, now):
    """Most recent time a StartCalendarInterval dict (or list of dicts) fired, before now."""
    cals = cal if isinstance(cal, list) else [cal]
    best = None
    for c in cals:
        found = None
        for days in range(0, 32):
            d = (now - dt.timedelta(days=days)).date()
            wd = c.get("Weekday")
            if wd is not None and (d.weekday() + 1) % 7 != wd % 7:  # launchd: 0/7 = Sunday
                continue
            if "Day" in c and d.day != c["Day"]:
                continue
            hours = [c["Hour"]] if "Hour" in c else range(23, -1, -1)
            found = next((t for h in hours
                          if (t := dt.datetime.combine(d, dt.time(h, c.get("Minute", 0)))) <= now), None)
            if found:
                break
        if found and (best is None or found > best):
            best = found
    return best


def every_days(p):
    args = p.get("ProgramArguments", [])
    try:
        return int(args[args.index("--every-days") + 1]) if "--every-days" in args else 0
    except (IndexError, ValueError):
        return 0


def schedule_text(p):
    if p.get("KeepAlive"):
        return "always on"
    cal = p.get("StartCalendarInterval")
    if cal:
        days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
        parts = []
        for c in cal if isinstance(cal, list) else [cal]:
            when = f"{c.get('Hour', 0):02d}:{c.get('Minute', 0):02d}"
            n = every_days(p)
            parts.append((f"{days[c['Weekday'] % 7]} " if "Weekday" in c else
                          f"every {n}d " if n > 1 else "daily ") + when)
        return ", ".join(parts)
    if p.get("StartInterval"):
        return f"every {p['StartInterval']}s"
    return "on load" if p.get("RunAtLoad") else "manual"


def log_errors(path, run_marker=None):
    """Error-looking lines in the last 60 lines of the log."""
    try:
        lines = Path(path).read_text(errors="replace").splitlines()[-60:]
    except OSError:
        return []
    return [l.strip()[:200] for l in lines if ERR.search(l)][-3:]


def https_problem():
    """The Mac Ops phone app needs `tailscale serve` (HTTPS → job viewer). None if it's set up."""
    try:
        r = subprocess.run(["/usr/local/bin/tailscale", "serve", "status", "--json"],
                           capture_output=True, text=True, timeout=15)
        cfg = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return "can't read `tailscale serve status` (is Tailscale running?)"
    if "127.0.0.1:8787" in json.dumps(cfg.get("Web", {})):
        return None
    return ("HTTPS address off, so the Mac Ops phone app can't load: "
            "/usr/local/bin/tailscale serve --bg --https=443 http://127.0.0.1:8787")


def check(plist_path, now):
    p = plistlib.loads(plist_path.read_bytes())
    label = p.get("Label", plist_path.stem)
    args = p.get("ProgramArguments", [])
    lc = launchctl(label)
    problems, notes = [], []

    # run_job.py state
    state = {}
    if "--name" in args:
        name = args[args.index("--name") + 1]
        f = APP_DIR / "state" / f"{name.lower().replace(' ', '-')}.json"
        try:
            state = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            pass
    finished = None
    if state.get("finished"):
        try:
            finished = dt.datetime.strptime(state["finished"], "%Y-%m-%d %H:%M")
        except ValueError:
            pass

    # setup mistakes
    joined = " ".join(args)
    if BAD_PY in args:
        problems.append(f"uses {BAD_PY} (Homebrew upgrades remove it → exit 78); use /opt/homebrew/opt/python@3.13/libexec/bin/python3")
    if "/tmp/" in joined or "/tmp/" in str(p.get("StandardOutPath", "")):
        problems.append("script or log lives in /tmp (wiped on reboot)")
    if p.get("StartCalendarInterval") and "run_job.py" not in joined:
        notes.append("not wrapped in run_job.py: no Mac/phone notification when it finishes")

    if not lc.get("loaded"):
        problems.append(f"not loaded: launchctl bootstrap gui/$(id -u) {plist_path}")

    # missed / stuck / failed
    if p.get("KeepAlive"):
        if lc.get("loaded") and not lc.get("pid"):
            problems.append(f"always-on job is not running (state: {lc.get('state') or '?'})")
    else:
        cal = p.get("StartCalendarInterval")
        if cal:
            due = last_scheduled(cal, now)
            installed = dt.datetime.fromtimestamp(plist_path.stat().st_mtime)
            n = every_days(p)
            if n > 1 and finished and state.get("rc") == 0 and (due.date() - finished.date()).days < n:
                due = None  # run_job.py skips until N days after the last good run
            if due and now - due > GRACE and (not finished or finished < due) and installed < due:
                problems.append(f"missed run: was due {due:%a %Y-%m-%d %H:%M}, last run {state.get('finished') or 'never'}"
                                " (Mac asleep/off? It runs on wake; check again after waking it)")
        if lc.get("state") == "running" and finished and now - finished > GRACE:
            problems.append("running for over 30 min: may be stuck on a macOS privacy 'Allow' prompt on screen")
        rc = state.get("rc")
        if rc not in (None, 0):
            problems.append(f"last run FAILED (exit {rc}): {state.get('message', '')[:160]}")
        elif rc is None and lc.get("last_exit") not in ("", "0", "(never exited)"):
            problems.append(f"launchd last exit code {lc['last_exit']}")

    if label == "com.example.job-viewer" and (why := https_problem()):
        problems.append(why)

    log = p.get("StandardErrorPath") or p.get("StandardOutPath")
    errs = log_errors(log) if log else []
    up = p.get("KeepAlive") and lc.get("pid")  # always-on job running now: old log errors are history
    if errs and not up and (state.get("rc") not in (None, 0) or not state):
        problems.extend(f"log: {e}" for e in errs)
    elif errs:
        notes.extend(f"log (older run?): {e}" for e in errs)

    result = state.get("message", "")
    if p.get("KeepAlive") and lc.get("pid"):
        result = f"up (pid {lc['pid']})"
    return {"label": label, "name": state.get("name") or label.replace("com.example.", ""),
            "schedule": schedule_text(p), "loaded": lc.get("loaded", False), "state": lc.get("state", ""),
            "last_run": state.get("finished") or "", "rc": state.get("rc"), "keepalive": bool(p.get("KeepAlive")),
            "result": result, "log": log or "", "problems": problems, "notes": notes}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", action="store_true")
    a = ap.parse_args()
    now = dt.datetime.now()
    jobs = [check(f, now) for f in sorted(AGENTS.glob("com.example.*.plist"))]
    outbox = sorted((APP_DIR / "outbox").glob("*.json")) if (APP_DIR / "outbox").exists() else []
    extra = []
    if outbox:
        extra.append(f"{len(outbox)} phone push(es) waiting in the outbox (no internet when the job ran?); "
                     "the viewer retries every 5 min")
    bad = [j for j in jobs if j["problems"]] or extra

    if a.json:
        print(json.dumps({"checked": f"{now:%Y-%m-%d %H:%M}", "jobs": jobs, "other": extra, "ok": not bad}, indent=2))
    elif a.brief:
        for j in jobs:
            mark = "✗" if j["problems"] else "✓"
            last = j["result"] if j["keepalive"] else (j["last_run"] or "no run yet")
            print(f"{mark} {j['name']} ({j['schedule']}): {last}"
                  + (f" — {j['problems'][0]}" if j["problems"] else ""))
        for e in extra:
            print(f"! {e}")
    else:
        print(f"Scheduled jobs, checked {now:%Y-%m-%d %H:%M}\n")
        print(f"{'Job':<16} {'When':<14} {'Last run':<17} {'Result'}")
        for j in jobs:
            res = "running" if j["state"] == "running" and not j["keepalive"] else (
                "ok" if j["rc"] == 0 or (j["keepalive"] and not j["problems"]) else (
                    "FAILED" if j["rc"] is not None else "-"))
            last = "-" if j["keepalive"] else (j["last_run"] or "never")
            print(f"{j['name'][:16]:<16} {j['schedule'][:14]:<14} {last[:17]:<17} "
                  f"{res}  {j['result'][:70]}")
        print()
        for j in jobs:
            for x in j["problems"]:
                print(f"PROBLEM  {j['name']}: {x}")
            for x in j["notes"]:
                print(f"note     {j['name']}: {x}")
        for e in extra:
            print(f"PROBLEM  {e}")
        print("\ndone: " + ("all jobs OK" if not bad else f"{sum(len(j['problems']) for j in jobs) + len(extra)} problem(s)"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
