---
name: employer-reply
description: Handle a reply from an employer to a sent job application (screening questions, interview invite, test task, offer, rejection) - save it, check it for red flags, draft the answer in the user's voice, and log it. Use when the user pastes an employer's email or jobboard.example message, says "they replied", or asks to answer a screening question or interview request.
---

The project database is `~/Desktop/centralized_projects`. Run every command from there and follow
its hard rules (`CLAUDE.md`): only facts from `profile.md` and `projects/`, never invent experience,
confidential entries stay generic. Sending is the user's call: draft only, and send nothing
(email, message, form) until the user approves that exact text in this conversation.

## 1. Find the application and save the message

1. Find the folder in `applications/sent/` (match company, role or posting link; ask if two match).
   If the reply is to an application not in the database, say so and ask before creating one.
2. Save the message word for word as `received-<n>.md` (next free number) in that folder, with a
   short header:
   ```
   From: <name and role as signed> (<channel: email / jobboard.example message>, replying to <what>)
   Received: <YYYY-MM-DD, time PHT>
   Answered: pending
   ```
   Keep the employer's name and contact details only in this folder (the assistant folder's daily
   note and TODO describe them generically, e.g. "the Senior AI Automation employer").

## 2. Check for red flags

Read the message, `job.md`, the letter you sent and earlier `received-*/reply-*` files. Flag to
the user, before drafting:

- **Money or ID before a contract:** requests for government ID, bank or GCash details, payment for
  training, equipment or "verification", or a check to deposit. Advise sending none of these
  before a signed contract and, for ID, before a verified company identity.
- **Moving off-platform early:** to Telegram/WhatsApp, or a request to install software or give
  remote access to your machine.
- **Mismatches with the posting:** hours (e.g. full-time vs 20 hrs/week), pay, role, company name.
  List the questions to settle before agreeing.
- **Unpaid work:** a test task bigger than ~2 hours, or one that looks like real production work.
  Suggest a scope or a paid trial.

## 3. Draft the answer

- Answer every question asked, numbered the same way. Short, plain, specific.
- Facts come from `profile.md`, the `projects/` entries named in `projects.md`, and what the
  user tells you. Be honest about gaps: name what's familiar, what's new, and how they'd close it.
  Unknown fact → `[FILL: …]` and ask; don't guess.
- Rate, hours, schedule, start date: `profile.md` → `## Application defaults`, unless the user
  says otherwise for this job. Never accept a lower rate or longer hours on the user's behalf.
- Interview invites: propose times from the defaults' schedule and convert to the employer's time
  zone when given. Test tasks: confirm scope and deadline before starting.
- Sign like the earlier letters (`Thank you,` + full name).
- Write it to `reply-<n>.md` (same number as the message it answers) and show it to the user.
  Edit until they approve.

## 4. After the user sends it

1. Set `Answered: <date> (reply-<n>.md)` in `received-<n>.md`.
2. Log it: `python3 scripts/applications.py sent <folder> --reply "<date>: <who> <asked what>; answered <date> (reply-<n>.md). <next step>."`
   (keeps the original sent date).
3. New durable facts about the user (a skill, a correction to the work history) go in
   `profile.md` (or a project's `## My notes`) so later letters use them.
4. Commit: `git add -A applications profile.md projects && git commit -m "chore(applications): log reply from <company>"`. Don't push.
5. In `~/Desktop/assistant`: log one line to the daily note
   (`python3 scripts/assistant.py log "Job hunt: …"`) and add or update a TODO for the next step
   (e.g. "wait for the response; confirm hours before agreeing"), without third-party names.

Offers and rejections follow the same steps. For an offer, list the contract terms to check
(rate, hours, payment method and schedule, notice period, IP clause, conflict with the day job's
outside-work rules) before the user accepts.
