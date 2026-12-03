---
name: add-project-source
description: Add a folder to the central project database's watched sources so its projects get catalogued and kept up to date.
---

Folder to add: $ARGUMENTS

1. Look at the folder. Decide whether it is one project (use `--single`) or a folder holding
   several projects. Decide the category (personal, school or work) and whether it is employer or
   client code (add `--confidential`). If the projects are mostly reports, slides, screenshots or
   BI workbooks rather than code, add `--documents`. If it is a flat pile of files from several
   different projects, ask before sorting them into one sub-folder per project, since the sync
   makes one entry per folder. Ask the user only if something is genuinely unclear.
2. Run `python3 ~/Desktop/centralized_projects/scripts/sync.py add-source <folder> [flags]`.
3. Run `python3 ~/Desktop/centralized_projects/scripts/sync.py sync --only <folder name>` and
   report the new entries.
