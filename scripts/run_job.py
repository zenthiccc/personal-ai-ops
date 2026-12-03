#!/usr/bin/env python3
"""Run a scheduled job, then notify the Mac (clickable) and the iPhone (ntfy push).

Usage (from a launchd plist's ProgramArguments):
    run_job.py --name "Job Scout" --open ~/path/to/output.md --log ~/Library/Logs/x.log -- CMD ARGS...

Mac notification (terminal-notifier; plain osascript fallback if it is blocked or missing):
- Text = the job's last "ALERT:" line, else its last "done:" line, else its last output line.
- Success: clicking opens --open. Failure (non-zero exit): title says FAILED, clicking opens --log.

Phone push (only if ~/Library/Application Support/job-notify/config.json has "ntfy_topic"):
- Body = what the job wrote to the file in $JOB_PHONE_FILE (full results, readable with the Mac
  asleep), else the one-line summary. Tapping opens the job's page in job_viewer.py over Tailscale.
- No internet: the push is saved in outbox/ and re-sent by the next run_job.py or by
  job_viewer.py (checks every 5 minutes), marked with the time the job ran.

--every-days N: launchd can't schedule "every N days", so the plist fires daily and this skips
(silently, exit 0) unless the last successful run was N or more calendar days ago. A failed
last run never blocks the next day's try.

Before running, waits up to 3 minutes for internet (launchd fires missed jobs right on wake,
before Wi-Fi is back). Sets JOB_NOTIFY=1 for the child so jobs can skip their own notifications.
Records each run in state/<slug>.json for job_viewer.py.
"""
import argparse
import datetime
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

NOTIFIER_PATHS = ["/opt/homebrew/bin/terminal-notifier", "/usr/local/bin/terminal-notifier"]
APP_DIR = Path.home() / "Library" / "Application Support" / "job-notify"
OUTBOX = APP_DIR / "outbox"
PHONE_MAX = 3800  # ntfy allows 4096 bytes before turning the message into an attachment


def log(msg):
    print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] run_job: {msg}", file=sys.stderr, flush=True)


def config():
    try:
        return json.loads((APP_DIR / "config.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def online(host="ntfy.sh", timeout=5):
    try:
        socket.create_connection((host, 443), timeout=timeout).close()
        return True
    except OSError:
        return False


def wait_for_internet(limit=180):
    start = time.time()
    while not online():
        if time.time() - start > limit:
            log(f"no internet after {limit}s; running anyway")
            return
        time.sleep(10)
    if time.time() - start > 5:
        log(f"waited {time.time() - start:.0f}s for internet")


# ---------------------------------------------------------------- Mac notification

def notify(title, message, target, group):
    message = (message or "finished")[:220]
    notifier = shutil.which("terminal-notifier") or next(
        (p for p in NOTIFIER_PATHS if Path(p).exists()), None)
    if notifier:
        cmd = [notifier, "-title", title, "-message", message, "-group", group, "-sound", "default"]
        if target:
            cmd += ["-open", Path(target).expanduser().resolve().as_uri()]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            return
        # Blocked in System Settings → Notifications (exit 3) or broken: fall back to a plain one.
        log(f"terminal-notifier failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:200]}")
    esc = lambda s: s.replace("\\", "\\\\").replace('"', "'")
    subprocess.run(["osascript", "-e", f'display notification "{esc(message)}" with title "{esc(title)}"'],
                   capture_output=True)


# ---------------------------------------------------------------- phone push (ntfy) + outbox

def _send(p):
    req = urllib.request.Request(p["url"], data=p["body"].encode(), method="POST", headers=p["headers"])
    urllib.request.urlopen(req, timeout=15).read()


def push_phone(slug, title, body, failed):
    """Push to ntfy; on failure keep it in the outbox for a later retry."""
    cfg = config()
    if not cfg.get("ntfy_topic"):
        return
    body = (body or "finished").strip()
    if len(body.encode()) > PHONE_MAX:
        body = body.encode()[:PHONE_MAX].decode(errors="ignore").rsplit("\n", 1)[0] + "\n… (more on the Mac)"
    origin = cfg.get("url") or f"http://{cfg['host']}:{cfg.get('port', 8787)}"  # url = HTTPS via tailscale serve
    click = f"{origin.rstrip('/')}/{cfg['token']}/{slug}" + ("/log" if failed else "")
    p = {"url": f"{cfg.get('ntfy_server', 'https://ntfy.sh')}/{cfg['ntfy_topic']}", "body": body,
         "ran": f"{datetime.datetime.now():%Y-%m-%d %H:%M}",
         "headers": {"Title": title.encode("ascii", "replace").decode(), "Click": click,
                     "Tags": "warning" if failed else "white_check_mark",
                     "Priority": "high" if failed else "default"}}
    try:
        _send(p)
    except OSError as e:
        OUTBOX.mkdir(parents=True, exist_ok=True)
        (OUTBOX / f"{time.time_ns()}-{slug}.json").write_text(json.dumps(p))
        log(f"phone push failed ({e}); saved to outbox for retry")


def flush_outbox():
    """Re-send saved pushes, oldest first. Returns how many were sent."""
    sent = 0
    for f in sorted(OUTBOX.glob("*.json")) if OUTBOX.exists() else []:
        try:
            p = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            f.unlink(missing_ok=True)
            continue
        if not p.get("late"):
            p["body"] = f"(Sent late. The job ran {p['ran']}.)\n" + p["body"]
            p["late"] = True
        try:
            _send(p)
        except OSError:
            f.write_text(json.dumps(p))
            break  # still offline; try again later
        f.unlink(missing_ok=True)
        sent += 1
    return sent


def record(slug, name, rc, message, out, log_path):
    """Save the last run so job_viewer.py knows which files it may show."""
    state = APP_DIR / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / f"{slug}.json").write_text(json.dumps({
        "name": name, "rc": rc, "message": message,
        "finished": f"{datetime.datetime.now():%Y-%m-%d %H:%M}",
        "open": str(Path(out).expanduser()) if out else "",
        "log": str(Path(log_path).expanduser()) if log_path else "",
    }, indent=2))


def days_until_due(slug, every):
    """Days left before the job is due again (0 = run now), from its last successful run."""
    try:
        st = json.loads((APP_DIR / "state" / f"{slug}.json").read_text())
        last = datetime.datetime.strptime(st["finished"], "%Y-%m-%d %H:%M").date()
    except (OSError, json.JSONDecodeError, KeyError, ValueError):
        return 0
    if st.get("rc") != 0:
        return 0
    return max(0, every - (datetime.date.today() - last).days)


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", required=True, help="notification title")
    p.add_argument("--open", help="file to open when the notification is clicked (success)")
    p.add_argument("--log", help="file to open when the notification is clicked (failure)")
    p.add_argument("--every-days", type=int, default=0,
                   help="run only if the last successful run was at least this many days ago")
    p.add_argument("--no-wait-net", action="store_true", help="don't wait for internet before running")
    p.add_argument("cmd", nargs=argparse.REMAINDER, help="-- command to run")
    a = p.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        p.error("no command given after --")

    slug = a.name.lower().replace(" ", "-")
    if a.every_days and (left := days_until_due(slug, a.every_days)) > 0:
        log(f"skipped: last successful run was under {a.every_days} days ago (next in {left} day(s))")
        return 0
    if not a.no_wait_net:
        wait_for_internet()
    flush_outbox()

    APP_DIR.mkdir(parents=True, exist_ok=True)
    phone_file = APP_DIR / f"phone-{slug}.txt"
    phone_file.unlink(missing_ok=True)
    env = {**os.environ, "JOB_NOTIFY": "1", "JOB_PHONE_FILE": str(phone_file), "PYTHONUNBUFFERED": "1"}
    last = done = alert = ""
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", env=env)
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            s = line.strip()
            if not s:
                continue
            last = s
            body = s.split("] ", 1)[-1] if s.startswith("[") else s  # drop "[timestamp] "
            if body.startswith("ALERT:"):
                alert = body
            elif body.startswith("done:") or body.startswith("done "):
                done = body
        rc = proc.wait()
    except OSError as e:
        log(f"could not start {cmd[0]}: {e}")
        rc, last = 127, str(e)

    if rc == 0:
        title, message, target = a.name, alert or done or last, a.open
        try:
            phone = phone_file.read_text().strip() or message
        except OSError:
            phone = message
    else:
        title, message, target = f"{a.name} FAILED (exit {rc})", last or "no output", a.log or a.open
        phone = f"{message}\n\nTap to open the log (Mac must be awake and on Tailscale)."
    phone_file.unlink(missing_ok=True)
    notify(title, message, target, "com.example." + slug)
    record(slug, a.name, rc, message, a.open, a.log)
    push_phone(slug, title, phone, rc != 0)
    return rc


if __name__ == "__main__":
    sys.exit(main())
