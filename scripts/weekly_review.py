#!/usr/bin/env python3
"""Weekly review: stale tasks, job health, job-hunt numbers. Writes notes/weekly/YYYY-Www.md (+ LATEST.md).

Usage:
    weekly_review.py              write this week's review and print it
    weekly_review.py --stale 10   call a task stale after 10 days (default 7)
    weekly_review.py --dry-run    print only, write nothing

Read-only except for the review file. Run weekly by launchd (com.example.weekly-review, Sat 10:00)
through run_job.py, which sends the Mac notification and the phone push ($JOB_PHONE_FILE).
The `weekly-review` skill uses this file to walk the user through pruning tasks.
Standard library only.
"""
import argparse
import datetime as dt
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TODO = ROOT / "tasks" / "TODO.md"
DAILY = ROOT / "notes" / "daily"
WEEKLY = ROOT / "notes" / "weekly"
APPS = Path.home() / "Desktop" / "centralized_projects" / "applications"
TASK = re.compile(r"^- \[ \] (?:\[(\d{4}-\d{2}-\d{2})\] )?(.*)$")
CHECK_WORDS = re.compile(r"^(check|confirm|verify|after )", re.I)
WAIT_WORDS = re.compile(r"\b(wait for|waiting|send the|tell the assistant|decide)\b", re.I)

sys.path.insert(0, str(Path(__file__).resolve().parent))


def open_tasks():
    """(section, date, text) for unchecked tasks outside Recurring & Completed."""
    out, section = [], ""
    for line in TODO.read_text().splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section.startswith(("Recurring", "Completed")):
            continue
        m = TASK.match(line.strip())
        if m:
            d = dt.date.fromisoformat(m.group(1)) if m.group(1) else None
            out.append((section, d, m.group(2).strip()))
    return out


def front_matter(p):
    try:
        text = p.read_text()
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    fm = {}
    for line in text.split("---", 2)[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip().strip('"')
    return fm


def job_hunt(since):
    if not APPS.exists():
        return None
    apps = [front_matter(f) | {"_dir": f.parent} for f in APPS.glob("**/projects.md") if "archive" not in f.parts]
    sent = [a for a in apps if a.get("status") == "sent"]
    def recent(a, key):
        try:
            return dt.date.fromisoformat(a.get(key, "")[:10]) >= since
        except ValueError:
            return False
    replied = [a for a in sent if a.get("reply")]
    new_replies = [a for a in replied if any(
        dt.date.fromtimestamp(f.stat().st_mtime) >= since for f in a["_dir"].glob("received-*.md"))]
    to_send = [a for a in apps if a.get("status") == "to-send"]
    return {
        "sent_total": len(sent),
        "sent_week": sum(recent(a, "sent_on") for a in sent),
        "replies_total": len(replied),
        "replies_week": len(new_replies),
        "to_send": len(to_send),
        "to_send_strong": sum(a.get("match") == "strong" for a in to_send),
        "drafted_week": sum(dt.date.fromtimestamp(a["_dir"].stat().st_mtime) >= since for a in to_send),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stale", type=int, default=7, help="days before an open task counts as stale")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    today = dt.date.today()
    since = today - dt.timedelta(days=7)
    year, week, _ = today.isocalendar()
    L = [f"# Weekly review — {year}-W{week:02d} ({today:%a %Y-%m-%d})", ""]
    phone = [f"Weekly review {today:%b %d}"]

    # ---- tasks
    tasks = open_tasks()
    due_checks = [t for t in tasks if t[1] and t[1] <= today and CHECK_WORDS.match(t[2])]
    someday = re.compile(r"^\((someday|later|optional)", re.I)
    stale = [t for t in tasks if t not in due_checks and not someday.match(t[2])
             and (not t[1] or (today - t[1]).days >= a.stale)]
    L += ["## Tasks", f"{len(tasks)} open. {len(due_checks)} check(s) due, {len(stale)} older than {a.stale} days (or undated).", ""]
    if due_checks:
        L += ["**Checks now due** (close them or run `check-jobs`):"]
        L += [f"- [{t[1]}] {t[2][:160]}" for t in due_checks] + [""]
    if stale:
        L += ["**Stale — keep, do, or drop?**"]
        for t in sorted(stale, key=lambda t: t[1] or dt.date.min):
            age = f"{(today - t[1]).days}d" if t[1] else "undated"
            hint = " (waiting on you)" if WAIT_WORDS.search(t[2]) else ""
            L.append(f"- {age}{hint}: {t[2][:160]}")
        L.append("")
    phone.append(f"Tasks: {len(tasks)} open, {len(stale)} stale, {len(due_checks)} checks due")

    # ---- scheduled jobs
    try:
        import jobs_status
        now = dt.datetime.now()
        jobs = [jobs_status.check(f, now) for f in sorted(jobs_status.AGENTS.glob("com.example.*.plist"))]
        bad = [j for j in jobs if j["problems"]]
        L += ["## Scheduled jobs", f"{len(jobs)} jobs, {len(bad)} with problems."]
        for j in jobs:
            last = j["result"] if j.get("keepalive") else (j["last_run"] or "no run yet")
            L.append(f"- {'✗' if j['problems'] else '✓'} {j['name']} ({j['schedule']}): {last}"
                     + (f" — {j['problems'][0]}" if j["problems"] else ""))
        L.append("")
        phone.append("Jobs: all OK" if not bad else "Jobs: " + "; ".join(f"{j['name']} ✗" for j in bad))
    except Exception as e:  # never let the review fail because of the checker
        L += ["## Scheduled jobs", f"(checker failed: {e})", ""]

    # ---- job-hunt skill copies for agy (scripts/mirror_skills.py)
    try:
        import subprocess
        r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "mirror_skills.py"), "--check"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode:
            stale_copies = [l for l in r.stdout.splitlines() if not l.startswith(("done:", "skip"))]
            L += ["## Skill copies out of date", "Run `python3 scripts/mirror_skills.py`:"] + [f"- {l}" for l in stale_copies] + [""]
            phone.append(f"Skill copies: {len(stale_copies)} out of date")
    except Exception:
        pass

    # ---- job hunt
    h = job_hunt(since)
    if h:
        L += ["## Job hunt (last 7 days)",
              f"- Sent: {h['sent_week']} this week, {h['sent_total']} total",
              f"- Replies: {h['replies_week']} new this week, {h['replies_total']} total",
              f"- Waiting to send: {h['to_send']} drafts ({h['to_send_strong']} strong), "
              f"{h['drafted_week']} drafted or updated this week", ""]
        phone.append(f"Job hunt: {h['sent_week']} sent, {h['replies_week']} new replies, {h['to_send']} drafts waiting")

    # ---- activity
    days = sorted(p.stem for p in DAILY.glob("*.md") if p.stem >= since.isoformat())
    L += ["## This week's activity", f"Daily notes on {len(days)} day(s): {', '.join(days) or 'none'}.", ""]

    # ---- quota nudge
    L += ["## Spare Claude quota?",
          "If this week's usage is low, queue one big task before the reset: the next milestone of a "
          "portfolio project, a batch of applications, or a backlog item from the list above. "
          "Ask the assistant: \"weekly review\" to pick one.", ""]
    phone.append("Spare Claude quota? Queue one big task before the reset.")

    text = "\n".join(L)
    print(text)
    if not a.dry_run:
        WEEKLY.mkdir(parents=True, exist_ok=True)
        out = WEEKLY / f"{year}-W{week:02d}.md"
        out.write_text(text + "\n")
        (WEEKLY / "LATEST.md").write_text(text + "\n")  # fixed path for the notification to open
        print(f"\nwrote {out}")
    if os.environ.get("JOB_PHONE_FILE"):
        Path(os.environ["JOB_PHONE_FILE"]).write_text("\n".join(phone) + "\n")
    print(f"done: {len(tasks)} open tasks ({len(stale)} stale, {len(due_checks)} checks due)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
