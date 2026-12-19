# centralized_projects

One Markdown entry per project I've built, pulled from my local code folders and GitHub, so an AI
chat can pick the best-fitting projects for a job and write the application.

## Use it

Open this folder in Claude Code (CLI or the VS Code extension), Codex, opencode or Gemini CLI, and
paste a job posting. The AI reads `CLAUDE.md` / `AGENTS.md` / `GEMINI.md`, picks the projects, and
replies with reasons, tailored bullets and a cover letter. It also saves them under
`applications/`. From any other folder in Claude Code, `/apply <posting or URL>` does the same.

## Applications

`applications/README.md` lists every application with links to its letter, grouped by how well I
match the posting (strong, medium, poor) and by whether it was sent. It is generated, as is the
folder layout, by `scripts/applications.py`:

| Task | Command |
| --- | --- |
| Check every application against the rules | `python3 scripts/applications.py check` |
| Mark one as sent | `python3 scripts/applications.py sent <part of the folder name> [--date YYYY-MM-DD]` |
| Rebuild the index after editing a header | `python3 scripts/applications.py index` |
| Start one by hand | `python3 scripts/applications.py new --company ... --role ... --match strong --posting <link>` |
| Exact subject, length and hash to paste | `python3 scripts/applications.py payload <part of the folder name>` |
| List (or archive) drafts not worth sending | `python3 scripts/applications.py prune [--apply]` |
| Send picked drafts through Chrome | `/send-applications` in Claude Code |
| Prepare for an interview or assessment | `/interview-prep` in Claude Code |

The check catches what a weaker model tends to get wrong: invented percentages and links, links
to confidential or private repos, Markdown or em dashes in the letter, contact details outside
the signature, and unfilled placeholders. Run it after any AI tool writes an application.

No API key is involved: summaries and letters come from the chat or CLI you are already logged into.

## Job Scout (daily, 07:00)

`scripts/scout.py` (launchd job `com.example.job-scout`) searches jobboard.example for the keywords in
`scout.json`, skips postings already in `applications/` and non-software titles, rates the rest
with one cheap headless Claude call, and drafts letters for the best strong and medium matches
(5 a day). The drafting model only gets read-only tools; the script writes the files and runs the
same check. It also re-checks every to-send draft and moves closed postings to
`applications/archive/`. Results: `applications/DIGEST.md`, a line in the assistant's daily note,
and a macOS notification. It commits locally and never sends anything.

Sending stays manual: run `/send-applications` in Claude Code. It shows the top picks, asks which
to send and how many points, fills the form in Chrome, and records them.

| Task | Command |
| --- | --- |
| See what a run would do (no writes, no AI) | `python3 scripts/scout.py --dry-run` |
| Re-check open/closed and rebuild the digest only | `python3 scripts/scout.py --no-search --no-draft` |
| Run the daily job now | `launchctl kickstart gui/$(id -u)/com.example.job-scout` |
| Log | `~/Library/Logs/job-scout.log` |
| Stop it | `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.example.job-scout.plist` |

Settings in `scout.json`: `keywords`, `daily_draft_cap`, `draft_matches`, the title `blocklist`
and `require_any` words, models, and `peso_per_point` (fill it in to see pesos per application).

## How it stays up to date

`scripts/sync.py` runs weekly, Mondays at 09:00 (launchd job `com.example.projects-sync`). It scans the
sources in `sources.json`, creates an entry for every new project, refreshes changed ones with a
headless `claude -p` run, archives projects that disappeared, rebuilds `INDEX.md`, then commits
and pushes. Log: `~/Library/Logs/projects-sync.log`.

| Task | Command |
| --- | --- |
| Sync now | `python3 scripts/sync.py sync` (or `/sync-projects`) |
| See everything | `python3 scripts/sync.py status` |
| Watch another folder | `python3 scripts/sync.py add-source ~/path [--single] [--category school] [--confidential] [--documents]` (or `/add-project-source`) |
| Entries still needing an AI summary | `python3 scripts/sync.py pending` |
| Run the daily job now | `launchctl kickstart gui/$(id -u)/com.example.projects-sync` |

## Editing entries

- Add context under `## My notes` in any entry; the sync never overwrites it.
- `hidden: true` keeps a project out of applications; `locked: true` stops the sync rewriting it;
  `no_repo_link: true` means the repo is private and must not be linked.
- Projects with no code on this machine: copy `projects/_template.md.example`.
- `profile.md` holds education, experience and contact details; edit it by hand.
- Instructions for the AI live in `docs/assistant-instructions.md` (copied to the three agent files on every sync).
