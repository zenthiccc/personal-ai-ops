---
name: interview-prep
description: Prepare the user for a job interview, screening call or online assessment from a sent application - a prep sheet with likely questions and answers from their real projects, a one-page quick review, a mock-interview script a friend can run, and an assessment plan - saved in the application folder and the Obsidian vault. Use when an employer books an interview or call, sends an assessment or test link, or the user says "prep me for the interview", "mock interview", or "help me get ready for the call/test".
---

The project database is `~/Desktop/centralized_projects`. Run every command from there and follow
its hard rules (`CLAUDE.md`): only facts from `profile.md` and `projects/`, never invent
experience, confidential entries (work) stay generic. The user reads prep in Obsidian, often on
the phone, so write short lines, callouts and diagrams, not walls of text.

## 1. Gather

1. Find the folder in `applications/sent/` (match company, role or posting link; ask if two match).
   Read `job.md`, `letter.md`, `projects.md` and every `received-*`/`reply-*` file, in order.
2. Pin down the facts and ask the user only for what is missing: date and time (PHT, and the
   employer's zone if known), length, format (video call, phone, async video, proctored test),
   who is on the call and their role, and any agenda. Convert times with the date's daylight
   saving rules.
3. Note anything the employer already asked or the user already claimed (screening answers,
   rates, hours). The interview will probe those; answers must stay consistent with them.
4. If the employer's identity or links look off (domain unrelated to the company, assessment on an
   unknown site, requests for ID, money or software installs), check and flag it first, as in the
   `employer-reply` skill's red flags.

## 2. Write the prep files (in the application folder)

Name each file as below and give it Obsidian properties (`tags: [job-hunt, interview]`, role,
company, contact, `interview: YYYY-MM-DDTHH:MM`, length, timezone, status, posting).

- **`interview-prep.md`**, the full notes:
  - A callout with what's known about the employer and the call, and how many minutes it lasts.
    For 30 minutes or less: a 60-second intro, answers of about 1 minute, 5 minutes saved for
    questions.
  - "The whole interview on one page": a Mermaid `mindmap` of the user's case for this role
    (3 to 6 themes from the posting, each with 2 or 3 evidence points and numbers), plus an
    "Honest gaps" branch.
  - **Before the call**: a checklist with times (setup 15 minutes before, the link tested, the
    personal Mac rather than the employer laptop, water, the letter open).
  - **60-second intro**, written to be spoken.
  - **Best stories** (2 to 4): situation, what *I* did, result with numbers, and what I'd do
    differently, each about 2 minutes, from `projects/` entries and their `## My notes`. Use each
    project's approved wording (for example LLM Deep Researcher: a solo project started from a
    course base app, naming the user's additions).
  - **Likely questions and what to say**: 10 to 15 questions drawn from the posting's duties,
    the letter's claims and the earlier screening answers. Give each a short answer outline and
    the evidence to name. Include the hard ones: each gap from `projects.md` → `## Gaps` (say what's
    familiar, what's new and how you'd close it), "how will you manage this with your current
    job?" (answer honestly, never claim the hours don't overlap; see `profile.md` →
    `## Application defaults`), rate and hours (the defaults; never go lower on the call without
    thinking it over).
  - **Questions to ask them**: 5 or 6, with the top 3 marked.
  - **Red lines**: what to decline on the call (lower rate than the floor, unpaid work over about
    2 hours, ID or money before a contract, schedules that break the day job).
  - Add a Mermaid diagram where it explains a system faster than words (a pipeline, an
    architecture the posting asks about). Check that each diagram is valid Mermaid.
- **`quick-review.md`**: one screen to read 10 minutes before the call: the mind map, pacing,
  the 60-second intro, one line per story, the top 3 questions to ask. Link `[[interview-prep]]`,
  `[[job]]`, `[[letter]]` and `[[mock-interview-script]]`.
- **`mock-interview-script.md`**: for a friend playing the interviewer. Who to play and in what
  tone, timing rules (cut answers at about 1 minute), the questions read aloud with ⭐ on the
  must-asks, a "Listen for" checklist under each in plain words, 2 or 3 curveballs, and a short
  feedback sheet. Fit it to the real length.
- **`assessment-prep.md`**, only for a test or assessment: what the platform usually includes,
  a timed practice plan before the test, setup (camera, mic, browser, personal Mac), rules on the
  day (no AI or second screen when proctored, honest and consistent personality answers), and
  when to stop (payment, ID, bank details, software installs).

## 3. Put it where the user reads it

Copy the prep files plus `job.md` and `letter.md` into the Obsidian vault, in a folder named
`Interview Prep - <contact or company> (<YYYY-MM-DD>)` at the vault's top level (the vault's
path is in `~/Desktop/assistant/memory/MEMORY.md` → Obsidian vault). If the interview
moves, update the date in both copies (properties, headings and the folder name) and keep them the
same (`cmp` each file).

## 4. Record it

1. Commit in `centralized_projects`:
   `git add <folder> && git commit -m "docs(applications): interview prep for <company>"`. Don't push.
2. In `~/Desktop/assistant`: add or update a TODO with the date and time (and a "prep the night
   before" item), and log one line to the daily note
   (`python3 scripts/assistant.py log "Job hunt: …"`), without third-party names.
3. After the call: ask how it went, add what was asked and what's next to `interview-prep.md`'s
   top callout, log the reply with `applications.py sent <folder> --reply "…"`, and update the TODO
   (for example a follow-up date 5 working days out).
