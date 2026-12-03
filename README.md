# Personal AI Ops

A personal operations system I run on my Mac. AI coding agents (Claude Code, Gemini/Antigravity
CLI, Codex) work from one folder of plain files, and a set of scheduled jobs runs in the
background. Every job reports to my Mac and my phone when it finishes.

This repo is the **public copy of the source**. My real workspace is a private repo. A scheduled
job (`scripts/publish_showcase.py`) rebuilds this copy every week. It copies an allowlist of
code and docs, redacts personal details and runs a privacy check before it pushes.
Personal data (memory, tasks, notes, job applications, logs) is never copied. Where those files
would be, this repo has small **example** files so the layout still makes sense.

> To see it running (phone app, live jobs, notifications), ask me for a demo.

## What it does

| Part | What it is | Code |
| --- | --- | --- |
| **Agent workspace** | One `AGENTS.md` rulebook and shared skills read by every AI tool. Memory, tasks and notes are Markdown files, so no agent or vendor owns the data | `AGENTS.md`, `.agents/skills/` |
| **Auto-sync hooks** | Claude Code and Antigravity hooks nudge the agent to save decisions to memory/tasks. If a session ends unsynced, they start a headless agent to do it | `scripts/hooks/sync_guard.py` |
| **Job runner** | Wraps every launchd job: waits for network after wake, records the run, sends a clickable Mac notification and a phone push with the full results, and retries failed pushes from an outbox | `scripts/run_job.py`, `launchd/` |
| **Mac Ops (phone app)** | A read-only PWA served over Tailscale only, behind a secret URL token: job outputs, logs, dashboards and the system map, with offline copies through a service worker | `scripts/job_viewer.py`, `scripts/viewer_assets/` |
| **Job health** | Checks every scheduled job: loaded, last exit code, missed runs, stuck runs, known error signatures in the logs | `scripts/jobs_status.py` |
| **Job Scout** | Daily job-board pipeline: search, de-duplicate, filter, rate each posting with a cheap model, draft applications with a stronger read-only model, validate the drafts against rules, file them. It never sends anything on its own | `job-hunt/scripts/scout.py`, `applications.py` |
| **Project database** | Scans local folders and GitHub, keeps one Markdown summary per project (redacting anything that looks like a secret), so an agent can pick relevant projects for a posting | `job-hunt/scripts/sync.py` |
| **Device health** | Mac battery/SSD wear log, and an iPhone battery dashboard built from the phone's Analytics files, pulled over USB or Wi-Fi with `pymobiledevice3` | `scripts/health_check.py`, `scripts/iphone_battery.py`, `scripts/iphone_pull.py` |
| **Weekly review** | Finds stale tasks, due checks, job health and job-hunt numbers for a Saturday review with the agent | `scripts/weekly_review.py` |
| **Backups** | Private repo pushed every 3 days after a `gitleaks` secret scan, with a GitHub Actions watchdog that emails me if backups stop | `scripts/backup_push.py`, `examples/github-actions/` |
| **This showcase** | Allowlist copy, regex redaction, banned-term and pattern check, gitleaks scan, then a mirror push | `scripts/publish_showcase.py`, `showcase/showcase.json` |

## How it fits together

```mermaid
flowchart LR
  subgraph Mac
    L[launchd schedules] --> R[run_job.py]
    R --> J1[Job Scout]
    R --> J2[Projects sync]
    R --> J3[Mac / iPhone health]
    R --> J4[Weekly review]
    R --> J5[Backup + showcase]
    R --> N[Mac notification]
    V[job_viewer.py]
  end
  R -- push with results --> P[ntfy] --> Phone
  Phone -- Tailscale only --> V
  A[AI agents: Claude Code, agy, Codex] -- read/write --> W[(AGENTS.md, skills, memory, tasks, notes)]
  A -. hooks .-> S[sync_guard.py] --> W
  J5 --> GH[(GitHub: private backup, public showcase)]
```

**[View the system map](https://zenthiccc.github.io/personal-ai-ops/)**: every job, schedule and file
location on one page ([source](notes/system-map.html)). It's the same page the phone app shows.

## Design choices

- **Plain files, any agent.** Rules, skills, memory and tasks are Markdown. Jobs are Python
  scripts under launchd, not features of one AI vendor, so I can switch tools without losing
  anything.
- **Standard library first.** Almost every script uses only the Python standard library and has
  `--help` and a `--dry-run`. There is no build step, and the phone app is plain HTML and JS.
- **AI with guardrails.** Models only get read-only tools. Scripts write the files and check what
  the model produced (no made-up numbers or links, no private repos, no leftover placeholders).
  Sending an application always needs my explicit approval.
- **Private by default.** Secrets stay in local config files outside the repo, the phone app
  listens only on the Tailscale interface, and both repos are scanned for secrets before every
  push.
- **Notify on everything.** Each job ends with a `done:` or `ALERT:` line that becomes the
  notification. A job that stops running is caught by `jobs_status.py` and by the backup
  watchdog.

## Layout

```
AGENTS.md                 rules every AI tool loads
.agents/skills/           shared skills (.claude/skills is a symlink to it)
.claude/, .agents/        hook settings for Claude Code and Antigravity CLI
scripts/                  jobs, the job runner, phone viewer, hooks
launchd/                  the real launchd schedules (paths redacted)
job-hunt/                 Job Scout, application checker, project database sync and their skills
memory/ tasks/ notes/     EXAMPLE files only; the real ones are private
examples/github-actions/  backup watchdog workflow from the private repo
showcase/showcase.json    what gets published here, and how it is redacted
```

Not included: a few private skills (employer-specific), personal scripts, and every data file.
Paths read `/Users/you` and job labels read `com.example.*` because the publisher rewrites them.

## Stack

Python 3 (standard library), launchd, git + GitHub Actions, gitleaks, Tailscale, ntfy,
terminal-notifier, pymobiledevice3, smartmontools, Claude Code / Antigravity CLI hooks and
headless mode, HTML/CSS/JS (PWA + service worker).
