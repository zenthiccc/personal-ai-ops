---
name: weekly-review
description: >-
  Run the weekly review with the user: prune stale tasks, close checks that are due, confirm the
  scheduled jobs are healthy, look at job-hunt numbers, and pick one big task for spare Claude
  quota. Use when the user says "weekly review", "review my week", "clean up my tasks", taps the
  Saturday review push, or asks what to work on with leftover quota.
---

# Weekly Review

The user has a demanding job and wants the system easy to read at a glance. This review keeps
`tasks/TODO.md` short and current. It runs in any AI tool.

## 1. Generate the review

```bash
/opt/homebrew/opt/python@3.13/libexec/bin/python3 scripts/weekly_review.py
```

It writes `notes/weekly/YYYY-Www.md` (and `LATEST.md`) with: open tasks, checks now due, stale
tasks (older than 7 days or undated; `(Someday)`/`(Later)`/`(Optional)` tasks are skipped), job
health (from `scripts/jobs_status.py`), job-hunt numbers, and the week's activity. launchd runs it
on its own every Saturday 10:00 (`com.example.weekly-review`) and pushes the summary to the phone.
If this week's file already exists and is from today, read it instead of re-running.

## 2. Walk through it with the user

Keep it fast: one short message per group, the user answers in one line.

1. **Checks due:** run the `check-jobs` skill for job-run checks and tick off the ones that pass.
   Ask the user about other checks (e.g. "did the Chrome update fix the flash?").
2. **Stale tasks:** show them as a numbered list, each with a suggested action:
   - *do* (it's small: offer to do it now if the assistant can),
   - *keep* (still wanted; add a next step or a date if it lacks one),
   - *someday* (prefix `(Someday)`),
   - *drop* (no longer wanted).
   Suggest *drop* or *someday* when a task has been waiting on the user for weeks. Also flag
   tasks that look already done or outdated (check the files they name, e.g. a project's
   PLAN.md, before suggesting). The user replies like `1 drop, 2 keep, 3 someday`.
3. **Job problems:** fix them with `check-jobs`.
4. **Job hunt:** one line on the numbers. If drafts are waiting and the user has apply points,
   offer `/send-applications`; if replies came in, offer `employer-reply`.
5. **Spare quota:** the user usually uses only 20–30% of the weekly Claude quota and wants the rest
   put to work, money-earning work first. Suggest one or two big tasks to queue (the next milestone
   of a portfolio project in `notes/topics/portfolio-project-ideas.md` or its PLAN.md, a batch of
   applications, a backlog build). Ask; don't start a big task without a yes.

## 3. Apply the answers

- Done → `python3 scripts/assistant.py done-task "<unique substring>"`.
- Drop → delete the line from `tasks/TODO.md` (don't move it to Completed). If it was a
  decision, say why in the log line.
- Someday / keep with a new step → edit the line in place; keep its original date.
- Log once: `python3 scripts/assistant.py log "Weekly review: <n> closed, <n> dropped, <n> kept; picked <big task>"`.
- Add the outcome to the bottom of this week's `notes/weekly/YYYY-Www.md` under `## Decisions`.

Never drop a work task or a money/security task without the user saying so explicitly.
