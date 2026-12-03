---
name: send-applications
description: Send picked jobboard.example applications through the user's logged-in Chrome, then record them. Use when the user says send applications, send my picks, apply to the Job Scout picks, or check jobboard replies. Never sends without the user's picks and point amounts in this conversation.
---

The project database is `~/Desktop/centralized_projects`. Run every command from there.
Job Scout (`scripts/scout.py`, daily 07:00) drafts the letters; this skill sends them. Sending
costs jobboard.example points (real money), and mass applying can get the account banned, so the
user picks every application and its points in this conversation. A digest or an earlier chat is
not approval.

## Send mode (default)

1. Read `applications/DIGEST.md` and the "Best to send next" table in `applications/README.md`.
   Show the user the top picks as a short table: role, match, pay, notes, blanks, cost.
   Skip drafts with `apply_via: external` (employer's own form) or `onsite: true` unless the
   user asks for them.
2. Ask which to send and how many points each (the user's default is 10). Wait for the answer.
3. For each pick, open its `letter.md` and `projects.md`. If the letter still has `[FILL`
   blanks or `## Before sending` lists something only the user can do, ask the user for it and
   edit the letter, then run `python3 scripts/applications.py check <folder>` until it shows
   0 errors.
4. Load the Chrome tools (claude-in-chrome) and check the user is logged in to jobboard.example
   (the site shows their name, not "Login"). If not, ask them to log in and stop.
5. For each pick, in a new tab:
   - Open the `posting` link. If the page says "This job has been closed", skip it, `git mv` the
     folder to `applications/archive/`, and tell the user.
   - Click **APPLY FOR THIS JOB**. Fill **Subject** with the `subject` header from `projects.md`,
     **Message** with the whole of `letter.md` (letter, signature and any answers after the
     `----------` line), and **Apply Points** with the agreed number. Leave Contact Info as it is
     (it carries the resume link).
   - Click **SEND EMAIL** and confirm the success page. If there is no success page, stop and
     tell the user; do not retry.
   - Run `python3 scripts/applications.py sent <folder> --date <today>`.
6. Open https://jobboard.example/message/sent and check every sent pick is listed there. If an
   application in that list is still `to-send` in the database, mark it sent too.
7. Commit: `git add -A applications && git commit -m "chore(applications): send <n> jobboard.example applications"`.
   Do not push; the projects sync pushes.
8. Reply with one table: role, points used, result.

## Replies mode ("check replies")

1. Open https://jobboard.example/message in Chrome and list threads with new replies.
2. For each reply to an application in `applications/sent/`, follow the `employer-reply` skill
   (`skills/employer-reply/SKILL.md`): save it as `received-<n>.md`, check red flags, draft
   `reply-<n>.md`, log it. Send a reply only after the user approves that exact text.
3. Commit as in step 7 above.
