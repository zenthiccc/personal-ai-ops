#!/usr/bin/env python3
"""Personal Assistant CLI helper for managing tasks, daily logs, and searching notes."""

import argparse
from datetime import datetime
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
TODO_FILE = ROOT / "tasks" / "TODO.md"
MEMORY_FILE = ROOT / "memory" / "MEMORY.md"
NOTES_DIR = ROOT / "notes"
DAILY_DIR = NOTES_DIR / "daily"


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def cmd_status(_args: argparse.Namespace) -> None:
    print("=== Personal Assistant Status ===")
    if TODO_FILE.exists():
        text = TODO_FILE.read_text(encoding="utf-8")
        open_tasks = re.findall(r"^- \[ \] (.+)$", text, flags=re.MULTILINE)
        done_tasks = re.findall(r"^- \[x\] (.+)$", text, flags=re.MULTILINE)
        print(f"Open tasks: {len(open_tasks)} | Completed: {len(done_tasks)}")
        for t in open_tasks[:10]:
            print(f"  [ ] {t}")
    daily_file = DAILY_DIR / f"{today_str()}.md"
    print(f"Today's note: {daily_file.relative_to(ROOT)} ({'exists' if daily_file.exists() else 'not created yet'})")


def cmd_add_task(args: argparse.Namespace) -> None:
    TODO_FILE.parent.mkdir(parents=True, exist_ok=True)
    text = TODO_FILE.read_text(encoding="utf-8") if TODO_FILE.exists() else "# Task Tracker\n"
    header = f"## {args.section}"
    entry = f"- [ ] [{today_str()}] {args.task}"
    if header in text:
        idx = text.index(header) + len(header)
        text = text[:idx] + f"\n{entry}" + text[idx:]
    else:
        text = text.rstrip() + f"\n\n{header}\n{entry}\n"
    TODO_FILE.write_text(text, encoding="utf-8")
    print(f"Added to {args.section}: {entry}")


def cmd_done_task(args: argparse.Namespace) -> None:
    if not TODO_FILE.exists():
        sys.exit("TODO.md not found.")
    lines = TODO_FILE.read_text(encoding="utf-8").splitlines()
    query = args.query.lower()
    completed_line = None
    new_lines = []
    for line in lines:
        if completed_line is None and line.startswith("- [ ] ") and query in line.lower():
            task_body = line[len("- [ ] "):]
            task_body = re.sub(r"^\[\d{4}-\d{2}-\d{2}\]\s*", "", task_body)
            completed_line = f"- [x] [{today_str()}] {task_body}"
            continue
        new_lines.append(line)

    if not completed_line:
        sys.exit(f"No open task matching '{args.query}' found.")

    text = "\n".join(new_lines) + "\n"
    header = "## Completed"
    if header in text:
        idx = text.index(header) + len(header)
        text = text[:idx] + f"\n{completed_line}" + text[idx:]
    else:
        text = text.rstrip() + f"\n\n{header}\n{completed_line}\n"
    TODO_FILE.write_text(text, encoding="utf-8")
    print(f"Completed: {completed_line}")


def cmd_log(args: argparse.Namespace) -> None:
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    daily_file = DAILY_DIR / f"{today_str()}.md"
    now_time = datetime.now().strftime("%H:%M")
    if not daily_file.exists():
        daily_file.write_text(f"# Daily Note — {today_str()}\n\n", encoding="utf-8")
    with daily_file.open("a", encoding="utf-8") as f:
        f.write(f"- **{now_time}** — {args.entry}\n")
    # Emit the confirmation only after the append and close both succeeded.
    suffix = " [sync-workspace]" if args.synced else ""
    print(f"Logged to {daily_file.relative_to(ROOT)}{suffix}")


def cmd_search(args: argparse.Namespace) -> None:
    pattern = re.compile(re.escape(args.query), re.IGNORECASE)
    targets = [MEMORY_FILE, TODO_FILE] + sorted(NOTES_DIR.rglob("*.md"))
    hits = 0
    for path in targets:
        if not path.exists():
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                print(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()}")
                hits += 1
    if hits == 0:
        print("No matches found.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Personal Assistant CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show open tasks and daily note status").set_defaults(func=cmd_status)

    p_add = sub.add_parser("add-task", help="Add a task to TODO.md")
    p_add.add_argument("task", help="Task description")
    p_add.add_argument("--section", default="Inbox / Next Up", help="Target section in TODO.md")
    p_add.set_defaults(func=cmd_add_task)

    p_done = sub.add_parser("done-task", help="Mark a matching task as completed")
    p_done.add_argument("query", help="Substring of the task to mark complete")
    p_done.set_defaults(func=cmd_done_task)

    p_log = sub.add_parser("log", help="Append a timestamped entry to today's daily note")
    p_log.add_argument("--synced", action="store_true",
                       help="Mark this entry as the final step of a verified workspace sync")
    p_log.add_argument("entry", help="Log text")
    p_log.set_defaults(func=cmd_log)

    p_search = sub.add_parser("search", help="Search across memory, tasks, and notes")
    p_search.add_argument("query", help="Search term")
    p_search.set_defaults(func=cmd_search)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
