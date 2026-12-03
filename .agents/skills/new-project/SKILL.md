---
name: new-project
description: >-
  Start a new personal coding project: create the folder with PLAN.md, AGENTS.md, CLAUDE.md,
  README.md and .gitignore, run git init, suggest dev tooling (MCP servers, plugins) for the stack,
  register it in the central project database, and add the next-step task. Use when the user picks a project idea to build ("let's build X", "start a project
  for X", "set up a repo for X"). Not for work projects (those are created on the work laptop).
---

# New Project

Personal projects live in `~/Desktop/code_stuff/<Name-With-Dashes>/` (e.g. `Cebu-Fuel-Prices`).
Example of the finished setup: `~/Desktop/code_stuff/Cebu-Fuel-Prices`.

## 1. Agree the scope (short)

Confirm in one message: name, one-sentence goal, why (portfolio piece, income, personal use), the
smallest first version, and the stack. Default to what the user already uses (Python with `uv`,
plain HTML or React for UI). If the idea came from `notes/topics/portfolio-project-ideas.md`, start
from what's written there. Check data sources or APIs the plan depends on **before** writing them
into the plan, and mark anything unchecked as unchecked.

## 2. Create the files

| File | Contents |
|---|---|
| `PLAN.md` | Goal and scope now vs later; verified facts about sources/APIs (with the date checked); known gotchas; data model or architecture; 3–6 milestones, each with a concrete "done when" check; rules (e.g. polite scraping: stop on 403/captcha/login wall) |
| `AGENTS.md` | Short rules for any AI tool: "Start every session with PLAN.md; work the next unfinished milestone and finish on its check"; "when a fact in PLAN.md turns out wrong, fix it there in the same change"; how to run things (`uv run …`); test rules |
| `CLAUDE.md` | Exactly `@AGENTS.md` (Claude Code reads it; other tools read AGENTS.md) |
| `README.md` | What it is, status, how to run, data sources and licences |
| `.gitignore` | `.venv/`, `__pycache__/`, `.pytest_cache/`, `.env`, `.DS_Store`, `node_modules/`, build output, raw downloaded data, local databases |

Then `git init`. Make the first commit only if the user wants one now. Create a GitHub repo only when
the user asks (default private), and never commit secrets or large raw data.

## 3. Suggest dev tooling

Look at the stack and propose **at most 3** MCP servers or plugins that would clearly help build
it, e.g. a database server for Postgres/SQLite/Supabase, a browser-testing server for a web UI, or
the official server of an API the project depends on. Skip this step when nothing clearly helps.

- **Check what's already there** (`claude mcp list`, `enabledPlugins` in `~/.claude/settings.json`,
  installed skills) and don't suggest duplicates. Claude in Chrome already covers browser testing.
- **Prefer a CLI that's already installed** (`gh`, `uv`, `sqlite3`, `psql`) when it does the job:
  every AI tool can run a CLI.
- **Portable only:** open-source, runs locally or self-hosted, standard MCP (stdio or HTTP), and
  preferably the vendor's official server. Check before suggesting that it exists and is maintained
  (recent commits/releases). Never suggest something you haven't checked.
- **Ask first.** List each one with a single line on what it would do for this project. Install
  only the ones the user approves.
- **Install at project scope:** `claude mcp add --scope project <name> -- <command>` writes
  `.mcp.json` in the project folder. API keys go in env vars or `.env`, never in `.mcp.json`. The
  user types plugin installs themselves (`/plugin install <name>@<marketplace>`).
- **Record them** in a "Dev tooling" section of the project's `AGENTS.md`: name, what it's for,
  how to start it, and which env vars it needs, so other AI tools (agy, Codex, Gemini CLI) can set
  up the same servers in their own config.

## 4. Register it

- Add it to the project database so applications can cite it. `~/Desktop/code_stuff` is already a
  watched source, so just catalogue it now:
  `python3 ~/Desktop/centralized_projects/scripts/sync.py sync --only <Name>`.
  A project outside the watched folders (see `~/Desktop/centralized_projects/sources.json`) needs
  the `add-project-source` skill first.
- `python3 scripts/assistant.py add-task "<Name>: open ~/Desktop/code_stuff/<Name> in a new session and start PLAN.md milestone 1 (<milestone title>)"`
- If it came from the ideas note, mark it there as started (date + folder).
- `python3 scripts/assistant.py log "Started project <Name> (~/Desktop/code_stuff/<Name>): <goal>"`.

## 5. Hand off

Tell the user the folder, the first milestone and its check, plus any dev tooling that was installed. Suggest building it in a fresh session
opened in that folder, so its AGENTS.md applies instead of this workspace's.
