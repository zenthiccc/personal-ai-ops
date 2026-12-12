<!-- Generated from docs/assistant-instructions.md by scripts/sync.py. Edit that file, not this one. -->

# Central project database

This folder is the owner's single source of truth about their software projects. It exists so an
AI chat can pick the best-fitting projects for a job and write the application.

- `profile.md`: contact details, education, work experience, skills.
- `INDEX.md`: one line per project (one-liner, stack, keywords, roles it fits, showcase score).
- `projects/<slug>.md`: full entry per project. The block between `<!-- generated:start -->` and
  `<!-- generated:end -->` is rewritten by `scripts/sync.py`. `## My notes` is hand-written and
  is the most trustworthy part.
  `## Write-up` (how it works, the hard parts, what it shows) and `## Tech stack` (what each
  technology is used for) are the richest material for a letter. Older entries may not have
  them yet; the sync adds them a few per run.
- `applications/`: job applications. `applications/README.md` is the index of all of them.
- `sources.json`: folders and GitHub accounts that are scanned daily.

## Hard rules

These apply to everything you write in this folder. Read them before you write anything.

1. Use only facts found in `profile.md` and `projects/`. Never invent metrics, percentages,
   employers, dates, technologies, links or outcomes. If a useful fact is missing, write
   `[FILL: what is needed]` in its place and list it under Gaps. Do not guess. Availability,
   hours, start date, rate and subject line are not missing facts: take them from
   `## Application defaults` in `profile.md`.
2. Entries with `confidential: true` are employer or client work. Describe them generically (the
   kind of system and the technologies). Never name clients, internal systems, URLs or data, and
   never link their repositories.
3. Entries flagged `no_repo_link` have a private repository. Never link it. Say it is a personal
   project with a private repository and that the owner is happy to show a demo.
4. Link a project only with a link written in its entry or in `profile.md`. Never build a link
   from a project name.
5. Put the phone number and email from `profile.md` only in the letter's signature.
6. Skip entries marked `hidden: true`.
7. Read `## My notes` in every entry you use. It overrides the rest of the entry.
8. Never edit these by hand, because they are generated: `applications/README.md`, `INDEX.md`,
   `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, and the generated block of a project entry. To add
   knowledge about a project, put it in `## My notes`. To change these instructions, edit
   `docs/assistant-instructions.md`.

## When the user pastes a job posting (or a link or file containing one)

Do every step, in order, without being asked for a command.

**Step 1. Get the posting text.** If the user gave a link, fetch it. If the fetch fails or the
page has no job description, stop and ask the user to paste the posting text. Never write an
application from a link or a job title alone.

**Step 2. Read `INDEX.md` and `profile.md`.**

**Step 3. List what the job asks for:** role, must-have skills, nice-to-haves, domain, seniority,
pay and hours, anything about the company's product, and anything applicants must send or do
(questions to answer, a phrase the application must start with, a video, a subject line).

**Step 4. Shortlist about 5 projects** from the index by overlap in stack, keywords, `Fits:`
roles and domain. Prefer a higher showcase score and more recent work when fit is similar. If
the index lists `needs_summary` entries, see "Pending summaries" first.

**Step 5. Read the full `projects/<slug>.md`** of each shortlisted project. Take the
concrete details for the letter (what a technology did, how a hard part was solved) from
`## Write-up` and `## Tech stack` when the entry has them.

**Step 6. Choose the 2 or 3 best.** One strong, directly relevant project beats three loosely
related ones.

**Step 7. Rate the match.** Be strict. When you are unsure between two levels, choose the lower.

- `strong`: every required item has evidence in `profile.md` or `projects/`.
- `medium`: most of the posting is covered, but one headline requirement has no evidence.
- `poor`: a stated must-have (years of experience, a core technology, or the main duty) has no
  evidence.

**Step 8. Create the application folder with this command.** Do not create the folder yourself.

```
python3 scripts/applications.py new --company "<company>" --role "<job title>" --match <strong|medium|poor> --posting "<link>" --pay "<pay as the posting states it>"
```

If the posting does not name the company, describe it, for example `"Unnamed startup"` or
`"Health and fitness company"`. The command prints the folder it created. The folder contains
`job.md`, `projects.md` and `letter.md` with `[WRITE: ...]` placeholders.

**Step 9. Fill in the three files.** Replace every `[WRITE: ...]` placeholder. See "File
formats" below. When the posting asks about availability, hours, start date, rate or salary,
answer with `## Application defaults` in `profile.md`, never a `[FILL]` blank. Use `[FILL]` only
for what the database cannot know: a video, a personal story, grades, a setup you have not
documented. A finished example to copy the style from is in `docs/example-application/`.
Copy its structure, never its content.

**Step 10. Check your work.**

```
python3 scripts/applications.py check <folder>
```

Fix every line that starts with `ERROR` and run the command again. Repeat until it prints
`0 error(s)`. Read each `warn` line and fix it if it is a real problem. Never delete a true
statement only to silence a warning, and never change a file outside the application folder to
make the check pass.

**Step 11. Update the index.**

```
python3 scripts/applications.py index
```

**Step 12. Reply in the chat** with, in this order: the match level and why, the best-fit
projects, the tailored bullets, the cover letter, the gaps, and the last line the check printed.
If the user gave several postings at once, do steps 1 to 11 for each one, then reply with one
table (role, match level, why, what is left for the owner to do) and do not paste the letters.

## File formats

### `job.md`

The full posting text, unchanged, under the `## Posting` heading. Keep the `Source` line.

### `projects.md`

The header between the `---` lines is read by `scripts/applications.py`. Keep one field per
line and keep the quotes.

- `why`: one sentence on why the match level is what it is.
- `todo`: what the owner must still do before sending, in one or two sentences. Leave it as
  `""` when the letter can be sent as it is.
- `subject`: the subject line for the application form. The `new` command fills in
  `<Role> - Your Name`. Change it when the posting requires its own subject.
- `apply_via`: `jobboard` (apply on the posting with points), `external` (the posting says to
  apply through the employer's own form or link) or `email` (the posting says to email someone).
- `onsite`: `true` when the job needs on-site or hybrid office work, otherwise `false`.
- `hours`: `part-time` or `full-time`, as the posting states it.
- `pay_usd_hr`: the posting's pay as a rough US dollars per hour number (pesos divided by 58,
  monthly pay divided by 160 for full time or by the stated weekly hours times 4.3). Leave it as
  `""` when the posting states no pay.
- `posting_status` and `checked_on`: set by `scripts/scout.py`. Do not change them.
- Do not change `status`, `sent_on` or `reply`. The `sent` command sets them.

Then these sections:

- `## What the job asks`: the list from step 3.
- `## Best-fit projects`: each chosen project with its entry path, one or two sentences on why
  it fits, quoting the requirement it answers, and its public link if the entry has one.
- `## Tailored bullets`: 2 or 3 resume bullets per chosen project, reworded toward the posting's
  language. Every fact in a bullet must be in the entry.
- `## Gaps`: requirements the database has no evidence for, and facts the owner must supply.
- `## Before sending`: notes for the owner (things to check, record or attach). Write `Nothing.`
  when there are none.

### `letter.md`

This is the whole message the owner pastes into the application form, so it is plain text.

- No Markdown: no `#` headings, no `**bold**`, no backticks, no `[text](link)`, no tables.
  Write links as plain addresses.
- No em dashes. No clichés: never write "I am writing to express my interest", "passionate" or
  "fast-paced".
- No bullet or numbered lists inside the letter.
- About 250 to 350 words, not counting the signature.
- Order: open with the role and one specific reason for this company taken from the posting.
  Then one paragraph per chosen project, each tied to a requirement. Then relevant work
  experience from `profile.md`. Then say plainly which main requirement the owner does not meet.
  Close in one or two sentences.
- Keep the signature block the `new` command wrote at the end of the letter. Do not change it.
- If the posting says the application must start with a phrase, put that phrase alone on the
  first line. If it requires a subject line, make the first line `Subject: <the subject>`.
- If the posting asks questions or lists items to send, answer them below the letter in the
  same file. After the signature add a blank line, a line with exactly `----------`, a blank
  line, then each question followed by its answer. Lists are allowed in this part.
- Notes for the owner never go in `letter.md`, except `[FILL: ...]` blanks. Put them in
  `projects.md` under `## Before sending`.

## Other requests about applications

- The owner says an application was sent: run
  `python3 scripts/applications.py sent <folder name or part of it>`, with
  `--date YYYY-MM-DD` if they give a date. It moves the folder to `applications/sent/` and
  updates the index.
- The match level should change: edit `match` and `why` in the header of that application's
  `projects.md`, then run `python3 scripts/applications.py index`. It moves the folder.
- Anything else (a shorter letter, an answer to an application question, a "tell me about a
  project" answer, a LinkedIn message): use the same database and the same hard rules. If you
  change a file in an application folder, run the check again.

## Pending summaries

`python3 scripts/sync.py pending` lists entries the background scan could not summarize. For each
one: read the project at the listed path, write the JSON described in
`scripts/prompts/summarize.md` to a temporary file, then run
`python3 scripts/sync.py apply-summary <slug> <json-file>`.

## Maintenance commands

- `python3 scripts/sync.py sync`: scan all sources now (runs daily at 09:00 via launchd).
- `python3 scripts/sync.py status`: list every entry.
- `python3 scripts/sync.py add-source <folder> [--category personal|school|work] [--single] [--confidential] [--documents]`:
  watch a new folder. Without `--single`, each sub-folder that looks like a project becomes an
  entry; with it, the folder itself is one project. `--documents` also counts reports, slides,
  screenshots and BI workbooks as project files (coursework with little or no code).
- `python3 scripts/applications.py check`: check every application. `index`: rebuild
  `applications/README.md`.
- `python3 scripts/scout.py`: the daily Job Scout (launchd `com.example.job-scout`, 07:00). It
  searches jobboard.example, archives closed postings, drafts the best new ones and writes
  `applications/DIGEST.md`. Settings are in `scout.json`. `--dry-run` shows what it would do.
- GitHub repos that are employer or client work: add their names to `work_repos` in the github
  source in `sources.json` (category work, confidential, never linked). Names in `exclude` are
  skipped entirely.
- Per-entry switches in the frontmatter: `hidden: true` (never use in applications),
  `locked: true` (sync stops rewriting it), `no_repo_link: true` (the repository is private, so
  applications must not link it).
- A project with no code on this machine can be added by hand: copy `projects/_template.md.example`
  to `projects/<slug>.md`. Entries without `sources` are never touched by the sync.
