---
name: sync-projects
description: Refresh the central project database now (scan local folders and GitHub for new or changed projects). Use when the user says they made a new project or asks to update the project database.
---

1. Run `python3 ~/Desktop/centralized_projects/scripts/sync.py sync` (it can take several
   minutes when many projects changed; run it in the background if needed).
2. Then run `python3 ~/Desktop/centralized_projects/scripts/sync.py pending`. If entries are
   listed, fill each one in as described in the "Pending summaries" section of
   `~/Desktop/centralized_projects/CLAUDE.md`.
3. Report which projects were added, updated or archived. $ARGUMENTS
