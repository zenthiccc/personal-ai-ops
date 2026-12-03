---
name: check-jobs
description: >-
  Check that the scheduled background jobs (Job Scout, Projects sync, Mac health, iPhone battery, job viewer, weekly
  review, assistant backup, showcase sync) ran and worked, explain and fix failures, and tick off "check that the job ran" tasks.
  Use when the user asks "did the jobs run?", "check the jobs", "is Job Scout working?", reports a
  missing notification, or a TODO asks to confirm a scheduled run.
---

# Check Scheduled Jobs

Works in any AI tool (and by hand over SSH from the phone). Run from `/Users/you/Desktop/assistant`.

## 1. Run the checker

```bash
/opt/homebrew/opt/python@3.13/libexec/bin/python3 scripts/jobs_status.py
```

It reads every `~/Library/LaunchAgents/com.example.*.plist`, launchd's state, the last run that
`scripts/run_job.py` recorded, the log tail, the phone-push outbox, and known setup mistakes. It
changes nothing. Exit 0 = all OK; exit 1 = see the `PROBLEM` lines. `--brief` gives one line per
job, `--json` gives the full data.

## 2. Fix each PROBLEM

| PROBLEM says | Cause | Fix |
|---|---|---|
| `not loaded` | Job was booted out (testing, a failed reload) | `launchctl bootstrap gui/$(id -u) <plist>`, then re-run the checker |
| `missed run` | Mac was asleep or off at the scheduled time. launchd runs it on wake, so this is often only late | If the Mac has been awake for a while since, `launchctl kickstart gui/$(id -u)/<label>` and watch the log |
| `last run FAILED (exit 78)` | The plist points at a missing interpreter (usually `/opt/homebrew/bin/python3` after a brew upgrade) | Point it at `/opt/homebrew/opt/python@3.13/libexec/bin/python3`, then `bootout` + `bootstrap` |
| `Operation not permitted` in the log | macOS privacy (TCC) blocks the binary from `~/Desktop` / `~/Documents` | Only Homebrew Python 3.13 is allowed. Use it, or ask the user to allow the binary in System Settings → Privacy & Security → Files and Folders / Full Disk Access |
| iPhone battery: `iPhone not reachable` / ALERT / exit 75 | Phone not plugged in and not on the Mac's Wi-Fi. Up to 3 days away it's a quiet note; from 4 days it alerts and the 21:00 run retries (the iPhone deletes daily files after ~7 days). "refused the connection" = pairing invalid. "no new Analytics file" = Share iPhone Analytics turned off. Check: `"$HOME/Library/Application Support/iphone-battery/venv/bin/python3" scripts/iphone_pull.py status`; last copy in `~/Library/Application Support/iphone-battery/state.json` | Connect the phone (same Wi-Fi or USB). Home but still unreachable: the iPhone's Private Wi-Fi Address for the home network must be Off (new router/SSID = turn it off again). Refused: re-pair (`iphone_pull.py pair`, tap Trust). See the table in `notes/topics/iphone-battery-report-shortcut.md` |
| Job loaded but `runs = 0` and never fires (`launchctl print gui/$(id -u)/<label>`) | Its switch is off in System Settings → General → Login Items & Extensions. Each job shows there under its link name ("python3 - Mac Health", "python3 - Job Scout", … from `~/Library/Application Support/job-notify/bin/`; plain `python3` before 2026-11-30); `sfltool dumpbtm` shows `disallowed` (its first use waits on an on-screen Allow; the user allowed it 2026-11-30, so a hang now means a new prompt: ask the user to look) | Ask the user to turn that row on. This can't be done from the command line |
| `running for over 30 min` | Usually an on-screen "Allow" prompt from a new binary touching Desktop/Documents | Ask the user to look at the Mac screen and click Allow |
| `last run FAILED` (other) | The job itself broke | Read the log around the failure (`tail -80 <log>`), fix the script, run the job by hand once, then `kickstart` |
| `always-on job is not running` | Job viewer crashed or Tailscale is down (it waits for Tailscale) | `tail ~/Library/Logs/job-viewer.log`; `tailscale status`; `launchctl kickstart -k gui/$(id -u)/com.example.job-viewer` |
| `uses /opt/homebrew/bin/python3`, `/tmp` | Setup mistake that will break later | Fix the plist now (see `automation-and-schedules`) |
| phone pushes in the outbox | No internet when the job ran | They retry on their own; if they stay, check `~/Library/Application Support/job-notify/config.json` and that ntfy.sh is reachable |

Notifications missing but the job is OK:
- Mac: `terminal-notifier -title t -message m; echo $?` → `3` means blocked: System Settings → Notifications → terminal-notifier → Allow.
- Phone: look for `run_job:` lines in the job's log (push failures are logged there).

Ask before changing a job's schedule, deleting a job or editing its script beyond the fix. Reloading a job that is already set up is fine without asking.

## 3. Close the loop

- Tick off TODO tasks that only asked to confirm a run that the checker now shows OK:
  `python3 scripts/assistant.py done-task "<unique substring>"`.
- If you fixed something, log it: `python3 scripts/assistant.py log "check-jobs: <what broke> → <fix>"`. Add a lasting gotcha to `automation-and-schedules` §5 if it is new.
- Reply with the checker's table (or "all N jobs OK, last runs …") plus one line per fix.
