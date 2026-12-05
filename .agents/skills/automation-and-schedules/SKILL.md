---
name: automation-and-schedules
description: >-
  Use this skill when the user wants to automate a workflow, write a custom utility
  script, or schedule a one-time timer or recurring background job.
---

# Workflow Automation & Scheduled Tasks

Works in any AI tool (Claude Code, Codex, Gemini CLI, Antigravity, …) operating in `/Users/you/Desktop/assistant`.

## 1. Writing Automation Scripts (`scripts/`)
- Place reusable scripts in `scripts/` (prefer Python 3 standard library or clean POSIX/zsh scripts).
- Make scripts idempotent and self-contained with `--help` output.
- Run the script once by hand and confirm its output before wiring it into a schedule.

## 2. Choosing a Scheduler

Pick by **how long the job must live**:

| Job must… | Use |
|---|---|
| Keep running after the AI tool closes, or be shared across tools (**default for recurring jobs**) | macOS **launchd** agent (§3) |
| Run only while the current AI session is open (reminder, poll, short timer) | The current tool's **native scheduler**: Claude Code → `CronCreate` / `/loop`; a tool exposing `schedule` + `manage_task` → use those (`DurationSeconds` for one-shot, `CronExpression` for recurring) |
| Run in the cloud with no access to this Mac's files | Claude Code `/schedule` (cloud routines) |

When the tool has no native scheduler, use launchd.

## 3. launchd Agent (tool-agnostic, persistent)

1. Write the job as a script in `scripts/` (never in `/tmp`). If it needs an AI, call a headless CLI from the script (e.g. `claude -p "..."`) and keep the command configurable, so it can switch to another CLI.
   Default frequency for background maintenance is **weekly**. Daily only when the user asks or the data goes stale fast (Job Scout).
2. Create `~/Library/LaunchAgents/com.example.<name>.plist` (label style of the existing jobs). Every job runs through `run_job.py` so it notifies the Mac and the phone when it finishes:
   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0"><dict>
     <key>Label</key><string>com.example.NAME</string>
     <key>Comment</key><string>What it does and when</string>
     <key>ProgramArguments</key><array>
       <string>/Users/you/Library/Application Support/job-notify/bin/python3 - Job Name</string>
       <string>/Users/you/Desktop/assistant/scripts/run_job.py</string>
       <string>--name</string><string>Job Name</string>
       <string>--open</string><string>/path/to/output.md</string>
       <string>--log</string><string>/Users/you/Library/Logs/NAME.log</string>
       <string>--</string>
       <string>/opt/homebrew/opt/python@3.13/libexec/bin/python3</string>
       <string>/Users/you/Desktop/assistant/scripts/NAME.py</string>
     </array>
     <key>WorkingDirectory</key><string>/Users/you/Desktop/assistant</string>
     <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
     <!-- Weekly: Weekday 0/7 = Sun, 1 = Mon … 6 = Sat. Drop Weekday for daily. -->
     <key>StartCalendarInterval</key><dict><key>Weekday</key><integer>1</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>
     <key>ProcessType</key><string>Background</string>
     <key>StandardOutPath</key><string>/Users/you/Library/Logs/NAME.log</string>
     <key>StandardErrorPath</key><string>/Users/you/Library/Logs/NAME.log</string>
   </dict></plist>
   ```
   `--open` must be a fixed path (write a `LATEST.md` copy if the output file name changes per run).
   **How the notification works:** `run_job.py` sends a clickable notification (`terminal-notifier`): clicking it opens the output, or the log if the job failed. The text comes from the job's last `done: …` line, so print one at the end. The wrapper sets `JOB_NOTIFY=1`; a job that sends its own notifications should skip them when that is set.
   The wrapper also records the run for `scripts/job_viewer.py` and pushes the summary to the user's iPhone (ntfy; config in `~/Library/Application Support/job-notify/config.json`). Tapping the push opens the output over Tailscale, so a new job needs no extra setup. The job's page is `<slug>` = `--name` lowercased with dashes.
   For a push that's readable with the Mac asleep, the job writes its full results as plain text (under about 3,800 bytes) to the file named in `$JOB_PHONE_FILE`. Without it, the push is the one-line summary.
3. Load, test-run and verify:
   ```bash
   plutil -lint ~/Library/LaunchAgents/com.example.NAME.plist
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.example.NAME.plist
   launchctl kickstart gui/$(id -u)/com.example.NAME          # test run: a notification should arrive
   python3 scripts/jobs_status.py                            # the new job must show "ok", no PROBLEM lines
   ```
4. Stop / remove:
   ```bash
   launchctl bootout gui/$(id -u)/com.example.NAME
   rm ~/Library/LaunchAgents/com.example.NAME.plist
   ```

## 5. Gotchas (all learned on this Mac)
- **Interpreter:** use `/opt/homebrew/opt/python@3.13/libexec/bin/python3`. As the plist's *first* argument, use a named link to it instead (`ln -s /opt/homebrew/opt/python@3.13/libexec/bin/python3 "$HOME/Library/Application Support/job-notify/bin/python3 - Job Name"`), so System Settings → Login Items shows "python3 - Job Name" rather than another bare "python3" (naming format the user chose 2026-11-30). It runs the same binary, so privacy grants carry over. Edit plists with `plistlib`, not `plutil -replace ProgramArguments.0` (that inserts instead of replacing). Never `/opt/homebrew/bin/python3` (Homebrew upgrades removed it on ~2026-11-14 → exit 78) and never `/usr/bin/python3` or `/bin/bash` for jobs that touch `~/Desktop` or `~/Documents`.
- **Renaming a job's Login Items name:** (1) `mv` the link in `job-notify/bin/`, (2) set `ProgramArguments[0]` in `~/Library/LaunchAgents/<label>.plist` to the new link path with plistlib, (3) `launchctl bootout` then `bootstrap` the plist. Do step 2 before 3 (a missing link fails the job). Update the `centralized_projects/scripts/` plist copy for Job Scout / Projects Sync. Verify with `scripts/jobs_status.py --brief`.
- **macOS privacy (TCC):** only Homebrew Python 3.13 is allowed into `~/Desktop` and `~/Documents` (and `~/Downloads` since 2026-11-30). Each protected folder is a separate grant: a new binary, or an allowed one touching a new protected folder (Downloads, iCloud Drive, removable volumes), hangs on an on-screen "Allow" prompt until clicked. A grant is permanent, but `brew upgrade` of python@3.13 replaces the binary and can bring the prompts back (Full Disk Access for that binary avoids per-folder prompts). Tell the user before the first run.
- **Missed runs:** launchd runs a missed `StartCalendarInterval` job on wake, before Wi-Fi is back. `run_job.py` waits up to 3 minutes for internet.
- **Manual run of an `--every-days N` job:** `launchctl kickstart` goes through `run_job.py`, which skips (exit 0, "skipped: last successful run was under N days ago") if it ran recently. To run it now, call the job's script directly; for one that needs the keychain (`gh`, git push) while you're in tmux/SSH, use a one-off launchd job (see `notes/topics/iphone-remote-access-tailscale.md` → "Keychain over SSH"), e.g. `sync.py sync --only <slug>` for one new project.
- **Logs** go in `~/Library/Logs/<name>.log`, not `/tmp` (wiped on reboot).
- **Phone push size:** keep `$JOB_PHONE_FILE` under ~3,800 bytes, or ntfy turns it into an attachment.
- Health check for every job: the `check-jobs` skill (`scripts/jobs_status.py`) flags the mistakes above.

## 4. Tracking (every scheduler)
Whenever you create or cancel a schedule, update `## Recurring & Scheduled` in [TODO.md](../../../tasks/TODO.md) with: what it does, when it fires, **which mechanism** (launchd label / tool name + job ID), and the stop command. A schedule created by one AI tool stays manageable from any other through that line.
Also update the system map (`notes/system-map.html`: schedule table, jobs diagram, changelog), as in `sync-workspace` step 3b.
