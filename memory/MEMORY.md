# Persistent Memory (EXAMPLE)

> Example file. The real memory is private. Agents load this file every session through
> `AGENTS.md`, so it holds durable facts, preferences and decisions, one line each, with dates.

## User Profile & Preferences
- **OS**: macOS (`zsh`), Homebrew Python 3.13 for scheduled jobs.
- **Communication style**: concise and direct; lead with the result.
- **Devices**: MacBook + iPhone, both on Tailscale; the phone reads job results through the Mac Ops PWA.

## Key Context & Conventions
- Prefer plain Markdown in `notes/` and `tasks/`, and standalone scripts in `scripts/`.
- (2026-11-27) Features must be AI- and platform-agnostic: plain files, open formats, local or self-hostable tools.
- (2026-11-27) Every scheduled job runs through `scripts/run_job.py` and notifies the Mac and the phone.
- (2026-11-29) launchd has no "every N days": schedule daily and pass `run_job.py --every-days N`.
- After every new feature, update `notes/system-map.html` (rule in `AGENTS.md`).
