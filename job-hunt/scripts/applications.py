#!/usr/bin/env python3
"""Create, check, index and file job applications.

  applications.py new --company NAME --role TITLE --match strong|medium|poor --posting URL [--pay TEXT]
                      [--apply-via jobboard|external|email] [--onsite] [--hours part-time|full-time]
                      [--pay-usd-hr N] [--subject TEXT]
  applications.py check [FOLDER ...]     validate applications (all of them when no folder is given)
  applications.py index                  rebuild applications/README.md and put folders in the right place
  applications.py sent FOLDER [--date YYYY-MM-DD] [--reply TEXT]

FOLDER is a path, a folder name, or any part of a folder name that matches exactly one application.
Standard library only.
"""
import argparse
import datetime
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync  # noqa: E402  (parse_entry, load_entries, ROOT)

ROOT = sync.ROOT
APPS = ROOT / "applications"
TO_SEND = APPS / "to-send"
SENT = APPS / "sent"
TIERS = [("strong", "1-strong", "Strong"), ("medium", "2-medium", "Medium"), ("poor", "3-poor", "Poor")]
TIER_DIR = {t: d for t, d, _ in TIERS}
TIER_LABEL = {t: l for t, _, l in TIERS}
HEADER_ORDER = ["role", "company", "match", "why", "pay", "posting", "subject", "apply_via", "onsite", "hours",
                "pay_usd_hr", "todo", "status", "posting_status", "checked_on", "sent_on", "reply"]
APPLY_VIA = ("jobboard", "external", "email")
HOURS = ("part-time", "full-time")
SCOUT_CONFIG = ROOT / "scout.json"
TOP_N = 6
FILES = ("job.md", "projects.md", "letter.md")
ANSWERS_RULE = "----------"
BANNED = ["i am writing to express my interest", "passionate", "fast-paced", "fast paced"]
URL_RE = re.compile(r"https?://[^\s<>\"'`\]]+")
BARE_RE = re.compile(r"(?<![@\w/.-])(?:[\w-]+\.)+(?:com|app|io|dev|org|net|ph|ai|me)(?:/[^\s<>\"'`\])]*)?", re.I)
NUM_RE = re.compile(r"(?<![\w.,])\d[\d,]*(?:\.\d+)?(?![\w])")


# ---------------------------------------------------------------- helpers

def read_app(folder):
    """Return (header dict, body) of the folder's projects.md."""
    text = (folder / "projects.md").read_text()
    fm, _, _, body = sync.parse_entry(text)
    return fm, body


def write_header(folder, fm, body):
    keys = [k for k in HEADER_ORDER if k in fm] + sorted(k for k in fm if k not in HEADER_ORDER)
    head = "---\n" + "\n".join(f"{k}: {json.dumps(fm[k], ensure_ascii=False)}" for k in keys) + "\n---\n\n"
    (folder / "projects.md").write_text(head + body.lstrip("\n"))


def all_apps():
    found = []
    for base in (TO_SEND, SENT):
        if base.exists():
            found += [p.parent for p in base.rglob("projects.md")]
    return sorted(found, key=lambda p: p.name)


def find_app(text):
    p = Path(text).expanduser()
    for cand in (p, Path.cwd() / text, APPS / text):
        if (cand / "projects.md").exists():
            return cand.resolve()
    hits = [a for a in all_apps() if text.strip("/").split("/")[-1] in a.name]
    if len(hits) == 1:
        return hits[0]
    names = "\n  ".join(a.name for a in (hits or all_apps()))
    sys.exit(f"'{text}' matches {len(hits)} applications. Use one of:\n  {names}")


def rel(path):
    return path.resolve().relative_to(ROOT).as_posix()


def profile_fields():
    text = (ROOT / "profile.md").read_text()
    name = re.search(r"^# (.+)$", text, re.M).group(1).strip()
    field = lambda label: (re.search(rf"^- {label}: (.+)$", text, re.M) or [None, ""])[1].strip()
    return {"name": name, "email": field("Email"), "phone": field("Mobile"),
            "github": field("GitHub"), "portfolio": field("Portfolio"), "linkedin": field("LinkedIn"),
            "text": text}


def signature(pf):
    return (f"{pf['name']}\n{pf['email']}\nGitHub: {pf['github']}\n"
            f"Portfolio: {pf['portfolio']}\nLinkedIn: {pf['linkedin']}\n")


def norm_url(u):
    u = u.strip().rstrip(".,;:)!?").lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    return u.rstrip("/")


def urls_in(text):
    full = [m.group(0) for m in URL_RE.finditer(text)]
    rest = URL_RE.sub(" ", text)
    bare = [m.group(0) for m in BARE_RE.finditer(rest)]
    return full, bare


def numbers_in(text):
    text = URL_RE.sub(" ", text)
    return {m.group(0).replace(",", "").rstrip(".") for m in NUM_RE.finditer(text)}


def database():
    """Facts the checker compares letters against."""
    pf = profile_fields()
    allowed, forbidden, secret_names = set(), {}, {}
    corpus = pf["text"]
    for u in sum(urls_in(pf["text"]), []):
        allowed.add(norm_url(u))
    for slug, e in sync.load_entries().items():
        fm, text = e["fm"], e["file"].read_text()
        corpus += "\n" + text
        gh = (fm.get("sources") or {}).get("github") or ""
        private = bool((fm.get("sources") or {}).get("github_private"))
        closed = fm.get("confidential") or fm.get("hidden")
        if gh and (closed or private or fm.get("no_repo_link")):
            why = ("confidential project" if fm.get("confidential") else "hidden project" if fm.get("hidden")
                   else "repo is private or marked no_repo_link: say it is private and offer a demo")
            forbidden[norm_url("github.com/" + gh)] = f"{fm.get('name', slug)} ({why})"
        if fm.get("confidential"):
            for n in {slug, gh.split("/")[-1]} - {""}:
                secret_names[n.lower()] = fm.get("name", slug)
        if not closed:
            for u in sum(urls_in(text), []):
                allowed.add(norm_url(u))
    allowed -= set(forbidden)
    return {"pf": pf, "allowed": allowed, "forbidden": forbidden, "secret_names": secret_names,
            "corpus": corpus, "numbers": numbers_in(corpus)}


# ---------------------------------------------------------------- check

def check_app(folder, db):
    """Return (errors, warnings) as lists of strings."""
    errors, warnings = [], []
    name = rel(folder)
    err = lambda f, msg, line=None: errors.append(f"ERROR  {name}/{f}{':' + str(line) if line else ''}: {msg}")
    warn = lambda f, msg, line=None: warnings.append(f"warn   {name}/{f}{':' + str(line) if line else ''}: {msg}")

    for f in FILES:
        if not (folder / f).exists():
            err(f, "file is missing")
    if errors:
        return errors, warnings
    for f in FILES:
        for i, line in enumerate((folder / f).read_text().splitlines(), 1):
            if "[WRITE" in line:
                err(f, "a [WRITE: ...] placeholder is still there. Replace it with real content", i)

    # header
    fm, body = read_app(folder)
    for key in ("role", "match", "why", "posting", "status"):
        if not str(fm.get(key) or "").strip():
            err("projects.md", f"header field '{key}' is empty")
    match, status = fm.get("match"), fm.get("status")
    if match and match not in TIER_DIR:
        err("projects.md", f"header 'match' is '{match}'. It must be strong, medium or poor")
    if status and status not in ("to-send", "sent"):
        err("projects.md", f"header 'status' is '{status}'. It must be to-send or sent")
    in_sent = SENT in folder.parents
    if status == "sent" and not in_sent:
        err("projects.md", "status is sent but the folder is not in applications/sent/. Run: applications.py index")
    if status == "to-send" and match in TIER_DIR and folder.parent != TO_SEND / TIER_DIR[match]:
        err("projects.md", f"match is {match} but the folder is not in to-send/{TIER_DIR[match]}/. Run: applications.py index")
    if status == "to-send":
        if not str(fm.get("subject") or "").strip():
            warn("projects.md", "header 'subject' is empty. Use '<Role> - <your name>' or the subject the posting requires")
        if fm.get("apply_via") and fm["apply_via"] not in APPLY_VIA:
            err("projects.md", f"header 'apply_via' is '{fm['apply_via']}'. It must be jobboard, external or email")
        if fm.get("hours") and fm["hours"] not in HOURS:
            err("projects.md", f"header 'hours' is '{fm['hours']}'. It must be part-time or full-time")
        if str(fm.get("pay_usd_hr") or "").strip() and usd_hr(fm) is None:
            err("projects.md", f"header 'pay_usd_hr' is '{fm['pay_usd_hr']}'. It must be a number or empty")
        if fm.get("apply_via") == "external":
            warn("projects.md", "apply_via is external: apply through the employer's own form, not with jobboard points")
    for section in ("## Best-fit projects", "## Tailored bullets", "## Gaps"):
        if section not in body:
            err("projects.md", f"section '{section}' is missing")

    # job.md
    job = (folder / "job.md").read_text()
    if len(job.split()) < 60:
        err("job.md", "the posting text is missing or too short. Paste the full posting")

    # letter.md
    pf = db["pf"]
    letter = (folder / "letter.md").read_text()
    lines = letter.splitlines()
    sig = set()
    for i, line in enumerate(lines):
        if line.strip() == pf["name"]:
            j = i
            while j < len(lines) and lines[j].strip():
                sig.add(j)
                j += 1
    if not sig:
        err("letter.md", f"no signature. End the letter with the name line '{pf['name']}' followed by the contact lines")
    elif not any(pf["email"] in lines[i] for i in sig):
        warn("letter.md", "the signature has no email address")
    rule = next((i for i, l in enumerate(lines) if l.strip() == ANSWERS_RULE), len(lines))
    phone_digits = re.sub(r"\D", "", pf["phone"])[-10:]

    for i, line in enumerate(lines):
        n, low, s = i + 1, line.lower(), line.strip()
        if "—" in line:
            err("letter.md", "em dash. Use a comma, a period or 'to'", n)
        for phrase in BANNED:
            if phrase in low:
                err("letter.md", f"banned phrase '{phrase}'", n)
        if re.match(r"#{1,6} ", s) or "**" in line or "`" in line or re.search(r"\]\(", line) or s.startswith("> ") \
                or re.match(r"\|.*\|$", s):
            err("letter.md", "Markdown syntax. letter.md must be plain text (no #, **, backticks, [text](link), tables)", n)
        if i < rule and re.match(r"([-*•]|\d+[.)]) ", s):
            err("letter.md", "bullet or numbered list inside the letter. Write it as sentences", n)
        if i not in sig:
            if pf["email"] and pf["email"].lower() in low:
                err("letter.md", "email address outside the signature", n)
            if phone_digits and phone_digits in re.sub(r"\D", "", line):
                err("letter.md", "phone number outside the signature", n)
        for word, owner in db["secret_names"].items():
            if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", low):
                err("letter.md", f"names the confidential project '{owner}'. Describe it generically", n)
        full, bare = urls_in(line)
        for u in full + bare:
            nu = norm_url(u)
            if any(nu == f or nu.startswith(f + "/") for f in db["forbidden"]):
                continue  # reported below for every file
            if nu in db["allowed"] or nu == norm_url(str(fm.get("posting") or "")):
                continue
            if u in full:
                err("letter.md", f"link not found in profile.md or a usable project entry: {u}", n)
            elif i not in sig:
                warn("letter.md", f"looks like a link that is not in the database: {u}", n)

    for f in ("letter.md", "projects.md"):
        for i, line in enumerate((folder / f).read_text().splitlines(), 1):
            for u in sum(urls_in(line), []):
                nu = norm_url(u)
                for bad, why in db["forbidden"].items():
                    if nu == bad or nu.startswith(bad + "/"):
                        err(f, f"link to {why}. Remove the link", i)
            if f == "projects.md":
                if pf["email"] and pf["email"].lower() in line.lower():
                    err(f, "email address outside the letter's signature", i)
                if phone_digits and phone_digits in re.sub(r"\D", "", line):
                    err(f, "phone number outside the letter's signature", i)

    # invented figures
    body_lines = [l for i, l in enumerate(lines) if i not in sig and not l.startswith("Subject:")]
    text = "\n".join(body_lines)
    known = db["numbers"] | numbers_in(job)
    for pct in sorted(set(re.findall(r"\d[\d,]*(?:\.\d+)?\s?%", text))):
        num = re.sub(r"[,%\s]", "", pct)
        if not re.search(rf"(?<![\d.]){re.escape(num)}\s?(%|percent)", db["corpus"] + job):
            err("letter.md", f"'{pct}' is not in profile.md, projects/ or the posting. Never invent metrics")
    for num in sorted(numbers_in(text) - known, key=lambda x: float(x)):
        if len(re.sub(r"\D", "", num)) >= 2:
            warn("letter.md", f"number '{num}' is not in profile.md, projects/ or the posting. Confirm it is not invented")

    # length and blanks
    words = len("\n".join(l for i, l in enumerate(lines) if i < rule and i not in sig
                          and not l.startswith("Subject:")).split())
    if not 250 <= words <= 350:
        warn("letter.md", f"the letter is {words} words (target 250 to 350, not counting the signature or answers)")
    blanks = letter.count("[FILL")
    if blanks:
        warn("letter.md", f"{blanks} [FILL: ...] blank(s) for the owner to fill in")
    return errors, warnings


def cmd_check(args):
    folders = [find_app(f) for f in args.folders] or all_apps()
    db = database()
    total_e = total_w = 0
    for folder in folders:
        errors, warnings = check_app(folder, db)
        total_e += len(errors)
        total_w += len(warnings)
        for line in errors + ([] if args.quiet else warnings):
            print(line)
    if not args.folders and render_index() != (APPS / "README.md").read_text():
        print("ERROR  applications/README.md is out of date. Run: python3 scripts/applications.py index")
        total_e += 1
    print(f"\n{len(folders)} application(s) checked: {total_e} error(s), {total_w} warning(s).")
    if total_e:
        print("Fix every ERROR line, then run the check again.")
    return 1 if total_e else 0


# ---------------------------------------------------------------- index

INTRO = """# Applications

Generated by `python3 scripts/applications.py index`. Do not edit this file by hand: change the
header at the top of an application's `projects.md` and run the command again.

- `to-send/`: drafted, not sent yet, grouped by how well I match the posting:
  `1-strong/`, `2-medium/`, `3-poor/`.
- `sent/`: already sent.

What the three levels mean:

- **Strong**: the required items all have evidence in my projects or work history.
- **Medium**: most of the posting is covered, but one headline requirement is not.
- **Poor**: a stated must-have (years, a core technology, or the main duty) has no evidence.

Each application folder has three files:

- `letter.md`: the whole message to paste, as plain text. It is the letter, then the answers to
  the posting's questions when it asks any. Select all, copy, paste. Search it for `[FILL` first.
- `projects.md`: the match level and why, the projects picked, resume bullets, gaps, and a
  `## Before sending` list when there is more to do than fill in blanks.
- `job.md`: the posting text and its link.

"Blanks" is the number of `[FILL: ...]` items still open in the letter.
"""


def cell(text):
    return str(text or "").replace("|", "/").replace("\n", " ").strip()


def title(fm):
    return cell(fm.get("role")) + (f" ({cell(fm['company'])})" if fm.get("company") else "")


def open_links(folder, fm):
    base = folder.resolve().relative_to(APPS).as_posix()
    links = f"[letter]({base}/letter.md) · [notes]({base}/projects.md)"
    return links + (f" · [posting]({fm['posting']})" if fm.get("posting") else "")


def scout_config():
    try:
        return json.loads(SCOUT_CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def usd_hr(fm):
    try:
        v = str(fm.get("pay_usd_hr") or "").strip().lstrip("$")
        return float(v) if v else None
    except ValueError:
        return None


def is_true(v):
    return v is True or str(v).strip().lower() in ("true", "yes", "1")


def priority(folder, fm):
    """Return (score, notes) for a to-send application. Higher is better to send first."""
    cfg = scout_config()
    baseline = float(cfg.get("pay_baseline_usd_hr", 10))
    score = {"strong": 30, "medium": 20, "poor": 10}.get(fm.get("match"), 0)
    notes = []
    if is_true(fm.get("onsite")):
        score -= 20
        notes.append("on-site")
    via = fm.get("apply_via") or ""
    if via == "external":
        score -= 15
        notes.append("employer's own form")
    elif via == "email":
        score -= 3
        notes.append("apply by email")
    pay = usd_hr(fm)
    if pay is not None and pay < baseline:
        score -= 5
        notes.append(f"pay about ${pay:g}/hr")
    blanks = (folder / "letter.md").read_text().count("[FILL") if (folder / "letter.md").exists() else 0
    if blanks:
        score -= 3 * blanks
        notes.append(f"{blanks} blank(s)")
    if fm.get("hours") == "part-time":
        score += 3
        notes.append("part-time")
    if fm.get("posting_status") == "closed":
        score -= 100
        notes.append("posting closed")
    return score, notes


def cost_text():
    cfg = scout_config()
    pts = int(cfg.get("points_per_application", 10))
    peso = cfg.get("peso_per_point")
    return f"{pts} pts" + (f" (₱{pts * float(peso):,.0f})" if peso else "")


def best_to_send(apps=None):
    """The top to-send applications by priority, best first: [(score, notes, folder, fm)]."""
    apps = apps if apps is not None else [(f,) + read_app(f) for f in all_apps()]
    ranked = []
    for f, fm, _ in apps:
        if fm.get("status") != "sent" and fm.get("match") in TIER_DIR:
            score, notes = priority(f, fm)
            ranked.append((score, notes, f, fm))
    ranked.sort(key=lambda x: x[2].name, reverse=True)  # newest first among equal scores
    ranked.sort(key=lambda x: -x[0])
    return ranked[:TOP_N]


def render_best(apps):
    top = best_to_send(apps)
    out = [f"## Best to send next ({len(top)})\n",
           "Ranked by match level, then penalties for on-site work, the employer's own form, pay below the "
           "baseline and open blanks, and a bonus for part-time. Cost is per application.\n",
           "| # | Role | Match | Pay (from posting) | Notes | Cost | Open |",
           "|---|------|-------|--------------------|-------|------|------|"]
    for i, (score, notes, f, fm) in enumerate(top, 1):
        out.append(f"| {i} | {title(fm)} | {TIER_LABEL[fm['match']]} | {cell(fm.get('pay')) or 'Not stated'} | "
                   f"{cell(', '.join(notes)) or 'Ready'} | {cost_text()} | {open_links(f, fm)} |")
    return out + [""]


def render_index():
    apps = [(f,) + read_app(f) for f in all_apps()]
    out = [INTRO] + render_best(apps)
    n = 0
    for tier, _, label in TIERS:
        group = [(f, fm) for f, fm, _ in apps if fm.get("status") != "sent" and fm.get("match") == tier]
        group.sort(key=lambda x: title(x[1]).lower())
        group.sort(key=lambda x: x[0].name[:10], reverse=True)  # newest first
        out.append(f"## To send: {label} match ({len(group)})\n")
        out.append("| # | Role | Why this level | Pay (from posting) | Open | Blanks | Before you send |")
        out.append("|---|------|----------------|--------------------|------|--------|-----------------|")
        for f, fm in group:
            n += 1
            blanks = (f / "letter.md").read_text().count("[FILL") if (f / "letter.md").exists() else 0
            todo = cell(fm.get("todo")) or ("Ready." if not blanks else "Fill in the blanks.")
            out.append(f"| {n} | {title(fm)} | {cell(fm.get('why'))} | {cell(fm.get('pay')) or 'Not stated'} | "
                       f"{open_links(f, fm)} | {blanks} | {todo} |")
        out.append("")
    other = [f for f, fm, _ in apps if fm.get("status") != "sent" and fm.get("match") not in TIER_DIR]
    if other:
        out.append("## To send: no match level yet\n")
        out += [f"- `{rel(f)}`" for f in other] + [""]
    sent = sorted([(f, fm) for f, fm, _ in apps if fm.get("status") == "sent"],
                  key=lambda x: (str(x[1].get("sent_on") or ""), title(x[1])), reverse=True)
    out.append(f"## Sent ({len(sent)})\n")
    out.append("| Sent on | Role | Match | Open | Reply |")
    out.append("|---------|------|-------|------|-------|")
    for f, fm in sent:
        out.append(f"| {cell(fm.get('sent_on'))} | {title(fm)} | {TIER_LABEL.get(fm.get('match'), '')} | "
                   f"{open_links(f, fm)} | {cell(fm.get('reply'))} |")
    return "\n".join(out) + "\n"


def place(folder, fm):
    """Move a folder to where its header says it belongs. Returns the (possibly new) path."""
    if fm.get("status") == "sent":
        target = SENT / folder.name
    elif fm.get("match") in TIER_DIR:
        target = TO_SEND / TIER_DIR[fm["match"]] / folder.name
    else:
        return folder
    if target.resolve() != folder.resolve():
        if target.exists():
            sys.exit(f"cannot move {rel(folder)}: {rel(target)} already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(target))
        print(f"moved {folder.name} -> {rel(target.parent)}/")
    return target


def cmd_index(args):
    for folder in all_apps():
        fm, _ = read_app(folder)
        place(folder, fm)
    (APPS / "README.md").write_text(render_index())
    print(f"wrote {rel(APPS / 'README.md')} ({len(all_apps())} applications)")
    return 0


# ---------------------------------------------------------------- new / sent

def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def cmd_new(args):
    print(rel(create(args)))
    return 0


def create(args):
    """Create an application folder with template files and return its path."""
    date = args.date or datetime.date.today().isoformat()
    folder = TO_SEND / TIER_DIR[args.match] / f"{date}-{slugify(args.company)}-{slugify(args.role)}"[:90].rstrip("-")
    existing = [a for a in all_apps() if a.name == folder.name or
                (args.posting and read_app(a)[0].get("posting") == args.posting)]
    if existing:
        sys.exit(f"an application for this posting already exists: {rel(existing[0])}")
    folder.mkdir(parents=True)
    pf = profile_fields()
    (folder / "job.md").write_text(
        f"# {args.role}\n\n- Source: {args.posting}\n- Fetched: {date}\n\n## Posting\n\n"
        "[WRITE: paste the full posting text here, unchanged]\n")
    fm = {"role": args.role, "company": args.company, "match": args.match,
          "why": "[WRITE: one sentence on why this match level]", "pay": args.pay or "Not stated",
          "posting": args.posting, "subject": args.subject or f"{args.role} - {pf['name']}",
          "apply_via": args.apply_via, "onsite": bool(args.onsite), "hours": args.hours or "",
          "pay_usd_hr": args.pay_usd_hr or "", "todo": "", "status": "to-send", "sent_on": "", "reply": ""}
    body = (
        f"# {args.role}, {args.company}\n\n"
        "## What the job asks\n\n[WRITE: role, must-haves, nice-to-haves, pay and hours, and anything applicants must send]\n\n"
        "## Best-fit projects\n\n[WRITE: 2 or 3 projects. For each: name, `projects/<slug>.md`, the requirement it answers "
        "(quoted from the posting), and its public link if the entry has one]\n\n"
        "## Tailored bullets\n\n[WRITE: 2 or 3 resume bullets per chosen project]\n\n"
        "## Gaps\n\n[WRITE: requirements with no evidence in profile.md or projects/]\n\n"
        "## Before sending\n\n[WRITE: what the owner must still do (record a video, attach the resume, check a drafted answer), "
        "or the word Nothing]\n")
    write_header(folder, fm, body)
    (folder / "letter.md").write_text(
        "Hello,\n\n[WRITE: the letter, 250 to 350 words, plain text, no lists]\n\nThank you,\n\n" + signature(pf))
    return folder


def cmd_sent(args):
    folder = find_app(args.folder)
    fm, body = read_app(folder)
    already = fm.get("status") == "sent" and fm.get("sent_on")
    fm["status"] = "sent"
    # Logging a reply on an application sent earlier keeps its sent date unless --date is given.
    fm["sent_on"] = args.date or (fm["sent_on"] if already else datetime.date.today().isoformat())
    if args.reply:
        fm["reply"] = args.reply
    write_header(folder, fm, body)
    place(folder, fm)
    (APPS / "README.md").write_text(render_index())
    print(f"marked sent on {fm['sent_on']}: {folder.name}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new", help="create an application folder with template files")
    n.add_argument("--company", required=True)
    n.add_argument("--role", required=True)
    n.add_argument("--match", required=True, choices=list(TIER_DIR))
    n.add_argument("--posting", required=True, help="link to the posting")
    n.add_argument("--pay", default="")
    n.add_argument("--date", help="YYYY-MM-DD, default today")
    n.add_argument("--subject", default="", help="default: '<role> - <your name>'")
    n.add_argument("--apply-via", default="jobboard", choices=APPLY_VIA)
    n.add_argument("--onsite", action="store_true", help="the job needs on-site or hybrid office work")
    n.add_argument("--hours", default="", choices=("",) + HOURS)
    n.add_argument("--pay-usd-hr", default="", help="rough US dollars per hour, or leave out")
    n.set_defaults(fn=cmd_new)
    c = sub.add_parser("check", help="validate applications")
    c.add_argument("folders", nargs="*")
    c.add_argument("--quiet", action="store_true", help="show errors only")
    c.set_defaults(fn=cmd_check)
    sub.add_parser("index", help="rebuild applications/README.md").set_defaults(fn=cmd_index)
    s = sub.add_parser("sent", help="mark an application as sent")
    s.add_argument("folder")
    s.add_argument("--date", help="YYYY-MM-DD, default today")
    s.add_argument("--reply", default="")
    s.set_defaults(fn=cmd_sent)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
