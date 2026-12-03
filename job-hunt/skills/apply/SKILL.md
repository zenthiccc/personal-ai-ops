---
name: apply
description: Pick the best-fitting projects from the central project database for a job posting and write a cover letter. Use when the user pastes a job posting, job link or job description and wants an application, cover letter, or project picks.
---

The project database lives at `~/Desktop/centralized_projects`.

1. Read `~/Desktop/centralized_projects/CLAUDE.md` and follow its section
   "When the user pastes a job posting" exactly, using the posting in the arguments or the
   conversation: $ARGUMENTS
2. If the argument is a URL, fetch it; if it is a file path, read it.
3. Run every command from `~/Desktop/centralized_projects`. Create the folder with
   `python3 scripts/applications.py new`, and finish with `check` and `index`, as described there.
