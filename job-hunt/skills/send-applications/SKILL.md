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

1. Run `python3 scripts/applications.py index` (refreshes README.md and DIGEST.md), then read the
   "Best to send next" table in `applications/DIGEST.md`. It already leaves out drafts under the
   user's pay floor, poor matches, stale drafts and older duplicates. Skip `apply_via: external`
   (employer's own form) or `onsite: true` unless the user asks for them.
2. **One question for the whole batch.** For each pick, read `projects.md` (`todo`, `## Before
   sending`) and `letter.md`, and fill what you can from `profile.md` → `## Application defaults`
   (rate, hours, start date) before asking. Then show one numbered table: role, match, pay,
   proposed points (default 10), rate the letter quotes, hours the letter offers, and what is
   still open (blanks, unconfirmed figures, anything only the user can do). Ask the user to
   answer in one line, for example `5:15@12, 4:10, 1:5@12 night`: pick number, points, optional
   rate, optional note. Repeat the picks back by name and points before opening any form. Wait
   for the answer; a digest or an earlier chat is not approval.
3. Apply the answers: edit each letter for a changed rate, hours or blank, then run
   `python3 scripts/applications.py check <folder>` until it shows 0 errors (warnings are fine).
   Record a durable change of default (not a one-off) in `profile.md` → `## Application defaults`.
4. Load the Chrome tools (claude-in-chrome) and check the user is logged in to jobboard.example
   (the page shows **Account**, not "Login"). If not, ask them to log in and stop.
5. For each pick, in a new tab:
   - Run `python3 scripts/applications.py payload <folder>`. It prints the subject,
     `message_chars` and `message_sha256` of the exact message (all of `letter.md`, trailing
     newlines cut). `blanks` must be 0.
   - Open the `posting` link. If the page says "This job has been closed", skip it, `git mv` the
     folder to `applications/archive/`, and tell the user.
   - Click **APPLY FOR THIS JOB**. Fill **Subject** with the payload subject, **Message** with the
     whole of `letter.md` (letter, signature and any answers after the `----------` line), and
     **Apply Points** with the agreed number. Leave Contact Info as it is (it carries the resume
     link).
   - **Match check before sending.** Run in the page:
     `const v=document.querySelectorAll('textarea')[0].value; const h=await crypto.subtle.digest('SHA-256', new TextEncoder().encode(v)); JSON.stringify({len:v.length, sha:[...new Uint8Array(h)].map(b=>b.toString(16).padStart(2,'0')).join(''), pts:document.querySelector('input[placeholder="ex. 3"]').value, contact:document.querySelectorAll('textarea')[1].value.length})`
     `len` and `sha` must equal the payload's, `pts` the agreed points, and `contact` must not be 0.
     On any mismatch, refill the field and check again; never send a mismatch.
   - Click **SEND EMAIL** and confirm the success page ("successfully sent"). If there is no
     success page, stop and tell the user; do not retry.
   - Run `python3 scripts/applications.py sent <folder> --date <today>` (also refreshes
     DIGEST.md, so sent picks leave "Best to send" and "Needs you").
6. Open https://jobboard.example/message/sent and check every sent pick is listed there. If an
   application in that list is still `to-send` in the database, mark it sent too.
7. Commit only the application folders and README.md/DIGEST.md you changed:
   `git add applications/README.md applications/DIGEST.md <old and new folder paths> && git commit -m "chore(applications): send <n> jobboard.example applications"`.
   Do not push; the projects sync pushes. Close the tabs you opened.
8. Reply with one table: role, points used, rate, result.

## Pruning ("clean up the drafts")

`python3 scripts/applications.py prune` lists drafts under the pay floor, poor matches, drafts
older than 21 days and older duplicates. Show the list; run it with `--apply` (moves them to
`applications/archive/`, recoverable from git) only after the user says yes.

## Replies mode ("check replies")

1. Open https://jobboard.example/message in Chrome and list threads with new replies.
2. For each reply to an application in `applications/sent/`, follow the `employer-reply` skill
   (`skills/employer-reply/SKILL.md`): save it as `received-<n>.md`, check red flags, draft
   `reply-<n>.md`, log it. Send a reply only after the user approves that exact text.
3. Commit as in step 7 above.
