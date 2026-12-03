---
name: sync-workspace
description: >-
  Sync the conversation's durable outcomes into the assistant folder (memory, tasks, notes, index).
  Use when the user says sync / save / "update everything", and before ending any conversation
  that produced a decision, preference, task, correction, or reusable how-to.
---

# Sync Workspace

Sweep the whole conversation and write every durable outcome into `/Users/you/Desktop/assistant`, so the next session (in any AI tool) starts from current state. File formats and section names live in [knowledge-and-tasks](../knowledge-and-tasks/SKILL.md) → **File Conventions**; follow them.

## 1. Harvest

List every outcome from the conversation and assign each to exactly one bucket:

| Bucket | Goes to |
|---|---|
| Standing preference, personal/work context, agreed setup | `memory/MEMORY.md` |
| Task created, finished, or still pending for the user | `tasks/TODO.md` |
| Schedule / cron job created or cancelled | `tasks/TODO.md` → `## Recurring & Scheduled` |
| Reusable knowledge: how-to, runbook, decision + reasoning | `notes/topics/<slug>.md` (+ `notes/INDEX.md`) |
| What happened in this session | `notes/daily/YYYY-MM-DD.md` (`python3 scripts/assistant.py log "..."`) |
| **Correction** of something already stored | fix the original file in place |
| Only mattered inside this conversation | discard |

**Done when** every outcome has a bucket or is explicitly discarded.

## 2. Read before writing

Open each target file. Update an existing entry when one already covers the outcome; add a new one only for genuinely new material. A correction edits or annotates the stale passage itself, so wrong guidance never survives as sediment beside the fix.

## 3. Write

- Absolute dates (`2026-11-19`), never "today" / "last week".
- Topic notes hold the reusable result (final commands, the decision, the why), not a transcript.
- **Privacy rule:** store general guidance and the user's own decisions. Third parties' personal data (names, IDs, contact details) and employer material (employer repo URLs, code, data exports) stay out of this folder; describe them generically ("ID screenshots in a employer Slack self-DM").

## 3b. System map

If the conversation added or changed a feature (a script, scheduled job, skill, hook or integration), update `notes/system-map.html` so it matches: diagrams, the schedule table, "Where things live", "When you want to…", and a new dated entry at the top of the changelog (move `class="latest"` to it). Keep it a self-contained HTML file (inline CSS and SVG, system fonts, no external scripts, fonts or services), and keep secrets out of it (ntfy topic, viewer token, employer details, personal finances). There is nothing to publish: the phone reads the file live through `scripts/job_viewer.py` (`/<token>/map`). Skip this step when nothing about the system changed.

## 3c. Job-hunt skill copies

If the conversation changed a skill in `~/Desktop/centralized_projects/skills/`, run `python3 scripts/mirror_skills.py` so this folder's copies match (agy can't follow symlinked skills). Never edit the copies in `.agents/skills/` that contain a `.mirrored-from` file; edit the source.

## 4. Verify

- Every new topic note has a line in `notes/INDEX.md`.
- No outcome is recorded twice across files; cross-link instead (`[runbook](./topics/x.md)`).
- Completed tasks moved to `## Completed` with their date.
- If a feature changed, the system map has a changelog entry dated today.

**Done when** all three checks pass. Then report a changelog to the user: one line per file touched.
