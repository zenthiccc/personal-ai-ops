#!/usr/bin/env python3
"""Central project database sync.

Scans the sources in sources.json (local folders + GitHub), keeps one Markdown
entry per project in projects/, and regenerates INDEX.md.

  sync.py sync [--no-ai] [--force] [--only TEXT] [--backfill N] [--no-push] [--dry-run]
  sync.py status | pending
  sync.py add-source PATH [--category C] [--single] [--confidential] [--exclude NAME ...]
  sync.py apply-summary SLUG JSON_FILE     (used by a chat AI to fill a pending entry)

Python standard library only. Summaries come from an already-logged-in AI CLI
(default: `claude -p`); no API key is used. If the CLI is unavailable the entry
is saved with needs_summary: true and can be filled in later from a chat.
"""
import argparse
import concurrent.futures
import datetime
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECTS = ROOT / "projects"
CONFIG = ROOT / "sources.json"
PROMPT_FILE = ROOT / "scripts" / "prompts" / "summarize.md"
INSTRUCTIONS = ROOT / "docs" / "assistant-instructions.md"
CACHE = Path.home() / "Library" / "Caches" / "projects-db"
GEN_START = "<!-- generated:start -->"
GEN_END = "<!-- generated:end -->"
NOTES_STUB = (
    "## My notes\n\n"
    "<!-- Hand-written: metrics, impact, team context, anything the code does not show.\n"
    "     sync.py never overwrites this section. -->\n"
)

DEFAULT_IGNORE = {
    "node_modules", ".git", ".venv", "venv", "env", "__pycache__", "dist", "build",
    ".next", "target", ".godot", ".idea", ".vscode", "site-packages", "Pods",
    "vendor", ".cache", "coverage", ".pytest_cache", ".mypy_cache", "out",
}
MARKERS = {
    "package.json", "pyproject.toml", "requirements.txt", "project.godot", "cargo.toml",
    "go.mod", "pom.xml", "makefile", "build.gradle", "composer.json", "gemfile",
    "dockerfile", "setup.py", "cmakelists.txt",
}
LANG_BY_EXT = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".java": "Java", ".cpp": "C++",
    ".cc": "C++", ".hpp": "C++", ".c": "C", ".h": "C/C++ header", ".cs": "C#",
    ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift",
    ".kt": "Kotlin", ".gd": "GDScript", ".ipynb": "Jupyter Notebook", ".sql": "SQL",
    ".sh": "Shell", ".html": "HTML", ".css": "CSS", ".scss": "SCSS", ".vue": "Vue",
    ".svelte": "Svelte", ".r": "R", ".vba": "VBA", ".bas": "VBA", ".tf": "Terraform",
    ".sol": "Solidity", ".dart": "Dart", ".lua": "Lua",
}
# Counted as project files only for sources with "documents": true (coursework kept as reports,
# slides and screenshots rather than code).
DOC_EXTS = {
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".csv", ".png", ".jpg",
    ".jpeg", ".twb", ".twbx", ".pbix", ".md", ".txt",
}
FM_ORDER = [
    "name", "slug", "one_liner", "category", "status", "role", "period", "stack",
    "keywords", "fits_roles", "showcase_score", "links", "sources", "confidential",
    "hidden", "locked", "no_repo_link", "archived", "needs_summary", "fingerprint", "last_synced",
]
# Order of the groups in an entry's "## Tech stack" section.
STACK_LAYERS = ["Languages", "Frontend", "Backend", "Data & storage", "AI & LLM",
                "Automation & scraping", "Infra & deploy", "Testing & tooling", "Other"]
# Fields an older summary JSON must have; write_up and stack_details are added on the next
# summary (see backfill in cmd_sync).
CORE_REQUIRED = ["name", "one_liner", "summary", "what_i_built", "highlights", "stack",
                 "keywords", "fits_roles", "status", "role", "showcase_score"]
WRITEUP_HEADING = "## Write-up"
SUMMARY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "one_liner", "summary", "write_up", "what_i_built", "highlights",
                 "stack", "stack_details", "keywords", "fits_roles", "status", "role",
                 "showcase_score"],
    "properties": {
        "name": {"type": "string"},
        "one_liner": {"type": "string"},
        "summary": {"type": "string"},
        "problem": {"type": "string"},
        "write_up": {"type": "array", "items": {"type": "string"}},
        "what_i_built": {"type": "array", "items": {"type": "string"}},
        "highlights": {"type": "array", "items": {"type": "string"}},
        "technical_notes": {"type": "array", "items": {"type": "string"}},
        "stack": {"type": "array", "items": {"type": "string"}},
        "stack_details": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["layer", "tech", "used_for"],
            "properties": {"layer": {"type": "string", "enum": STACK_LAYERS},
                           "tech": {"type": "string"}, "used_for": {"type": "string"}}}},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "fits_roles": {"type": "array", "items": {"type": "string"}},
        "status": {"type": "string",
                   "enum": ["finished", "in-progress", "prototype", "coursework", "inactive"]},
        "role": {"type": "string"},
        "demo_url": {"type": "string"},
        "showcase_score": {"type": "integer", "minimum": 1, "maximum": 5},
    },
}
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*\S{6,}"),
    re.compile(r"\b[A-Fa-f0-9]{40,}\b"),
    re.compile(r"\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?:\.\d{1,3})?\b"),
]


# ---------------------------------------------------------------- helpers

def log(msg):
    print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def run(cmd, cwd=None, timeout=120, stdin=None, env=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def sha(text):
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "project"


def tilde(path):
    path, home = str(path), str(Path.home())
    return "~" + path[len(home):] if path.startswith(home) else path


def expand(path):
    return Path(os.path.expanduser(path)).resolve()


def load_config():
    cfg = json.loads(CONFIG.read_text())
    cfg.setdefault("sources", [])
    cfg.setdefault("summarizer", {})
    cfg["ignore"] = DEFAULT_IGNORE | set(cfg.get("ignore_dirs", []))
    return cfg


def redact(text):
    hits = 0
    for pat in SECRET_PATTERNS:
        text, n = pat.subn("[redacted]", text)
        hits += n
    return text, hits


# ---------------------------------------------------------------- entries

def parse_entry(text):
    """Return (frontmatter dict, head, generated, tail)."""
    fm, body = {}, text
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            for line in text[4:end].splitlines():
                if ":" not in line or line.lstrip().startswith("#"):
                    continue
                key, raw = line.split(":", 1)
                raw = raw.strip()
                try:
                    val = json.loads(raw)
                except ValueError:
                    low = raw.lower()
                    val = True if low in ("yes", "true") else False if low in ("no", "false") else raw
                fm[key.strip()] = val
            body = text[end + 4:].lstrip("\n")
    if GEN_START in body and GEN_END in body:
        head, rest = body.split(GEN_START, 1)
        gen, tail = rest.split(GEN_END, 1)
        return fm, head, gen, tail.lstrip("\n")
    return fm, "", "", body


def load_entries():
    entries = {}
    for f in sorted(PROJECTS.glob("*.md")):
        fm, head, gen, tail = parse_entry(f.read_text())
        fm.setdefault("slug", f.stem)
        entries[f.stem] = {"fm": fm, "tail": tail, "file": f, "has_writeup": WRITEUP_HEADING in gen}
    return entries


def dump_frontmatter(fm):
    keys = [k for k in FM_ORDER if k in fm] + sorted(k for k in fm if k not in FM_ORDER)
    lines = [f"{k}: {json.dumps(fm[k], ensure_ascii=False)}" for k in keys]
    return "---\n" + "\n".join(lines) + "\n---\n"


def bullets(items):
    return "\n".join(f"- {i}" for i in items if i) or "- (none recorded)"


def render_stack(details):
    groups = {}
    for d in details:
        layer = d["layer"] if d["layer"] in STACK_LAYERS else "Other"
        groups.setdefault(layer, []).append(d)
    out = ["## Tech stack (what each part is used for)"]
    for layer in STACK_LAYERS:
        if layer in groups:
            out += ["", f"**{layer}**", ""]
            out += [f"- {d['tech']}: {d['used_for']}" if d["used_for"] else f"- {d['tech']}"
                    for d in groups[layer]]
    return "\n".join(out) + "\n\n"


def render_entry(fm, summary, facts, tail):
    parts = [dump_frontmatter(fm), f"\n# {fm['name']}\n\n", GEN_START, "\n"]
    if summary:
        parts.append(f"## Summary\n\n{summary['summary']}\n\n")
        if summary.get("problem"):
            parts.append(f"## Problem it solves\n\n{summary['problem']}\n\n")
        if summary.get("write_up"):
            parts.append(f"{WRITEUP_HEADING}\n\n" + "\n\n".join(summary["write_up"]) + "\n\n")
        parts.append(f"## What I built\n\n{bullets(summary['what_i_built'])}\n\n")
        parts.append(f"## Highlights (resume-ready)\n\n{bullets(summary['highlights'])}\n\n")
        if summary.get("technical_notes"):
            parts.append(f"## Technical notes\n\n{bullets(summary['technical_notes'])}\n\n")
        if summary.get("stack_details"):
            parts.append(render_stack(summary["stack_details"]))
    else:
        parts.append("## Summary\n\n_Not summarized yet (needs_summary: true). "
                     "Run `python3 scripts/sync.py pending` or ask the AI chat to fill this in._\n\n")
        if facts.get("readme") and not fm.get("confidential"):
            parts.append("## README excerpt\n\n" + facts["readme"].strip() + "\n\n")
    f = ["## Facts (collected automatically)\n"]
    if facts.get("languages"):
        f.append("- Languages by file count: " + ", ".join(f"{k} ({v})" for k, v in facts["languages"]))
    if facts.get("commits"):
        mine = f", {facts['my_commits']} by me" if facts.get("my_commits") else ""
        f.append(f"- Commits: {facts['commits']}{mine}; contributors: {facts.get('authors', 1)}")
    if facts.get("first") and facts.get("last"):
        f.append(f"- Activity: {facts['first']} to {facts['last']}")
    if facts.get("files"):
        f.append(f"- Files: {facts['files']}")
    if facts.get("top_level") and not fm.get("confidential"):
        f.append("- Top level: " + ", ".join(f"`{n}`" for n in facts["top_level"]))
    parts.append("\n".join(f) + "\n")
    parts.append(GEN_END + "\n\n")
    tail = tail.strip()
    parts.append((tail + "\n") if tail else NOTES_STUB)
    text, hits = redact("".join(parts))
    if hits:
        log(f"  redacted {hits} secret-looking string(s) in {fm['slug']}")
    return text


# ---------------------------------------------------------------- discovery

def iter_files(path, ignore, cap=20000):
    n = 0
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in ignore and not d.startswith(".")]
        for name in filenames:
            if name.startswith("."):
                continue
            yield Path(dirpath) / name
            n += 1
            if n >= cap:
                return


def looks_like_project(path, documents=False):
    if (path / ".git").exists():
        return True
    try:
        for e in os.scandir(path):
            if not e.is_file():
                continue
            low = e.name.lower()
            ext = Path(low).suffix
            if low in MARKERS or low.startswith("readme") or ext in LANG_BY_EXT:
                return True
            if documents and ext in DOC_EXTS:
                return True
    except OSError:
        pass
    return False


def find_projects(root, max_depth, exclude, ignore, documents=False):
    found = []

    def walk(d, depth):
        try:
            children = sorted(os.scandir(d), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in children:
            if not e.is_dir(follow_symlinks=False) or e.name.startswith("."):
                continue
            if e.name in ignore or e.name in exclude:
                continue
            p = Path(e.path)
            if looks_like_project(p, documents):
                found.append(p)
            elif depth < max_depth:
                walk(p, depth + 1)

    walk(root, 1)
    return found


def github_slug(path):
    rc, out, _ = run(["git", "-C", str(path), "remote", "get-url", "origin"])
    m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", out.strip()) if rc == 0 else None
    return f"{m.group(1)}/{m.group(2)}" if m else None


_GH_READY = None


def gh_ready():
    """True when the gh CLI is installed and logged in."""
    global _GH_READY
    if _GH_READY is None:
        _GH_READY = bool(shutil.which("gh")) and run(["gh", "auth", "status"], timeout=20)[0] == 0
    return _GH_READY


def list_github(user):
    """Return (repos, complete). Uses gh when logged in (sees private repos), else the public API.

    complete is True only for the gh listing: the public API leaves out private repos, so its
    result must never be used to archive entries whose repo seems to be gone."""
    if gh_ready():
        fields = ("name,nameWithOwner,description,url,isPrivate,isFork,isArchived,"
                  "primaryLanguage,pushedAt,createdAt,homepageUrl")
        rc, out, err = run(["gh", "repo", "list", user, "--limit", "300", "--json", fields], timeout=60)
        if rc == 0:
            return [{
                "full_name": r["nameWithOwner"], "name": r["name"],
                "description": r.get("description") or "", "url": r["url"],
                "private": r["isPrivate"], "fork": r["isFork"],
                "language": (r.get("primaryLanguage") or {}).get("name") or "",
                "pushed_at": r.get("pushedAt") or "", "created_at": r.get("createdAt") or "",
                "homepage": r.get("homepageUrl") or "",
            } for r in json.loads(out)], True
        log(f"  gh repo list failed ({err.strip()[:120]}); falling back to public API")
    try:
        req = urllib.request.Request(
            f"https://api.github.com/users/{user}/repos?per_page=100&sort=updated",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "projects-db-sync"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
        return [{
            "full_name": r["full_name"], "name": r["name"],
            "description": r.get("description") or "", "url": r["html_url"],
            "private": r.get("private", False), "fork": r.get("fork", False),
            "language": r.get("language") or "", "pushed_at": r.get("pushed_at") or "",
            "created_at": r.get("created_at") or "", "homepage": r.get("homepage") or "",
        } for r in data], False  # public repos only: not complete
    except Exception as e:  # network down, rate limit, bad payload
        log(f"  GitHub listing failed: {e}")
        return [], False


def discover(cfg):
    """Return (candidates, github_ok). One candidate per project, local and GitHub merged."""
    cands, seen_paths, by_gh = [], set(), {}
    for src in cfg["sources"]:
        if src.get("type") not in ("folder", "single"):
            continue
        root = expand(src["path"])
        if not root.is_dir():
            log(f"  source missing, skipped: {src['path']}")
            continue
        if src["type"] == "single":
            paths = [root]
        else:
            paths = find_projects(root, src.get("max_depth", 3), set(src.get("exclude", [])),
                                  cfg["ignore"], bool(src.get("documents")))
        for p in paths:
            if str(p) in seen_paths:
                continue
            seen_paths.add(str(p))
            rel = p.name if src["type"] == "single" else str(p.relative_to(root))
            gh = github_slug(p) if (p / ".git").exists() else None
            if gh and gh.lower() in by_gh:
                continue  # second clone of the same repo
            c = {"path": p, "github": gh, "gh": None, "rel": rel,
                 "category": src.get("category", "personal"),
                 "confidential": bool(src.get("confidential")),
                 "documents": bool(src.get("documents"))}
            cands.append(c)
            if gh:
                by_gh[gh.lower()] = c
    github_ok = True
    for src in cfg["sources"]:
        if src.get("type") != "github":
            continue
        repos, ok = list_github(src["user"])
        github_ok = github_ok and ok
        skip = {n.lower() for n in src.get("exclude", [])}
        # Employer/client repos: category work, described generically, never linked.
        work = {n.lower() for n in src.get("work_repos", [])}
        for r in repos:
            key = r["full_name"].lower()
            if key in by_gh:
                by_gh[key]["gh"] = r
                continue
            if r["name"].lower() in skip or (r["fork"] and not src.get("include_forks")):
                continue
            cat = src.get("category", "personal")
            if re.search(r"(?i)\bcsci?[- ]?\d|\bcs\d|elective|homework|_hw\b|-hw\b", r["name"]):
                cat = "school"
            is_work = r["name"].lower() in work
            c = {"path": None, "github": r["full_name"], "gh": r, "rel": r["name"],
                 "category": "work" if is_work else cat, "confidential": is_work}
            cands.append(c)
            by_gh[key] = c
    return cands, github_ok


# ---------------------------------------------------------------- facts

CHANGED = []  # new/updated/archived slugs this run, for the phone push


def fingerprint(c, ignore):
    p = c["path"]
    if p is None:
        return "gh:" + (c["gh"] or {}).get("pushed_at", "")
    if (p / ".git").exists():
        rc, head, _ = run(["git", "-C", str(p), "rev-parse", "HEAD"])
        rc2, status, _ = run(["git", "-C", str(p), "status", "--porcelain"])
        if rc == 0 and rc2 == 0:
            return f"git:{head.strip()[:12]}:{sha(status)[:8]}"
    h = hashlib.sha1()
    for f in sorted(iter_files(p, ignore)):
        try:
            st = f.stat()
        except OSError:
            continue
        h.update(f"{f.relative_to(p)}|{st.st_size}|{int(st.st_mtime)}\n".encode("utf-8", "replace"))
    return "fs:" + h.hexdigest()[:16]


def my_identity():
    ids = set()
    for key in ("user.email", "user.name"):
        rc, out, _ = run(["git", "config", "--global", key])
        if rc == 0 and out.strip():
            ids.add(out.strip().lower())
    return ids


def collect_facts(path, ignore, me):
    facts = {}
    files = list(iter_files(path, ignore))
    facts["files"] = len(files)
    langs = Counter(LANG_BY_EXT[f.suffix.lower()] for f in files if f.suffix.lower() in LANG_BY_EXT)
    facts["languages"] = langs.most_common(6)
    try:
        facts["top_level"] = sorted(e.name for e in os.scandir(path) if not e.name.startswith("."))[:30]
    except OSError:
        facts["top_level"] = []
    for f in sorted(path.iterdir()):
        if f.is_file() and f.name.lower().startswith("readme"):
            try:
                facts["readme"] = f.read_text(errors="replace")[:1500]
            except OSError:
                pass
            break
    rc, out, _ = run(["git", "-C", str(path), "log", "--format=%ad|%ae|%an", "--date=short"]) \
        if (path / ".git").exists() else (1, "", "")
    lines = [l for l in out.splitlines() if l.count("|") >= 2] if rc == 0 else []
    if lines:
        rows = [l.split("|", 2) for l in lines]
        facts["commits"] = len(rows)
        facts["last"], facts["first"] = rows[0][0], rows[-1][0]
        facts["authors"] = len({r[1].lower() for r in rows})
        facts["my_commits"] = sum(1 for r in rows if r[1].lower() in me or r[2].lower() in me)
    elif files:
        times = []
        for f in files[:5000]:
            try:
                times.append(f.stat().st_mtime)
            except OSError:
                pass
        if times:
            facts["first"] = datetime.date.fromtimestamp(min(times)).isoformat()
            facts["last"] = datetime.date.fromtimestamp(max(times)).isoformat()
    return facts


def period(first, last):
    def fmt(d):
        try:
            return datetime.date.fromisoformat(d[:10]).strftime("%b %Y")
        except ValueError:
            return ""
    a, b = fmt(first or ""), fmt(last or "")
    return a if a == b or not b else f"{a} – {b}" if a else b


def cached_clone(full_name):
    dest = CACHE / full_name.replace("/", "__")
    CACHE.mkdir(parents=True, exist_ok=True)
    if (dest / ".git").exists():
        rc, _, _ = run(["git", "-C", str(dest), "pull", "--ff-only", "-q"], timeout=300)
        return dest if rc == 0 or any(dest.iterdir()) else None
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    if gh_ready():
        cmd = ["gh", "repo", "clone", full_name, str(dest), "--", "-q", "--filter=blob:none"]
    else:
        cmd = ["git", "clone", "-q", "--filter=blob:none", f"https://github.com/{full_name}.git", str(dest)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    rc, _, err = run(cmd, timeout=600, env=env)
    if rc != 0:
        log(f"  clone failed for {full_name}: {err.strip()[:160]}")
        return None
    return dest


# ---------------------------------------------------------------- summarizer

def extract_json(text):
    try:
        return json.loads(text)
    except ValueError:
        pass
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    return None


def valid_summary(d):
    if not isinstance(d, dict):
        return None
    if any(k not in d for k in CORE_REQUIRED):
        return None
    details = d.get("stack_details") or []
    d["stack_details"] = [
        {k: str(x.get(k, "")).strip() for k in ("layer", "tech", "used_for")}
        for x in (details if isinstance(details, list) else []) if isinstance(x, dict) and x.get("tech")]
    for k in ("write_up", "what_i_built", "highlights", "stack", "keywords", "fits_roles", "technical_notes"):
        v = d.get(k, [])
        d[k] = [str(x).strip() for x in v] if isinstance(v, list) else [str(v)]
    try:
        d["showcase_score"] = max(1, min(5, int(d["showcase_score"])))
    except (TypeError, ValueError):
        d["showcase_score"] = 2
    return d


def summarize(cfg, workdir, c, facts):
    s = cfg["summarizer"]
    if not s.get("enabled", True):
        return None
    prompt = PROMPT_FILE.read_text()
    if c["confidential"]:
        prompt += (
            "\n\n## CONFIDENTIAL WORK PROJECT\n"
            "This is client/employer code. Describe the work generically. Do NOT include: source "
            "code, credentials, API keys, hostnames, URLs, IP addresses, database or table names, "
            "client or customer names, people's names, or business data. Name the kind of system "
            "and the technologies only.\n")
    if c.get("documents"):
        prompt += (
            "\n\n## DOCUMENT-BASED PROJECT\n"
            "This folder holds coursework deliverables (reports, slides, screenshots, notebooks, "
            "BI workbooks) rather than a code repository. Read the PDFs with the Read tool, using "
            "the `pages` parameter in chunks of up to 20 pages for long files, and look at images. "
            "Packaged workbooks such as .twbx or .pbix cannot be opened; infer their content only "
            "from the other files. Describe the project, its data, methods, tools and findings. "
            "File names may be the only hint of the course; use the course code in `name` when it "
            "is clear. Set `status` to coursework.\n")
    context ={k: facts.get(k) for k in ("languages", "commits", "my_commits", "authors", "first", "last", "files")}
    context["category"] = c["category"]
    if c["gh"]:
        context["github_description"] = c["gh"]["description"]
        context["github_homepage"] = c["gh"]["homepage"]
    prompt += "\n\n## Facts already collected\n```json\n" + json.dumps(context, indent=1) + "\n```\n"
    prompt += "\nReturn JSON matching this schema:\n```json\n" + json.dumps(SUMMARY_SCHEMA) + "\n```\n"
    if s.get("command"):
        cmd = list(s["command"])
    else:
        cmd = [s.get("cli", "claude"), "-p", "--output-format", "json",
               "--json-schema", json.dumps(SUMMARY_SCHEMA),
               "--tools", "Read,Glob,Grep", "--allowedTools", "Read,Glob,Grep",
               "--no-session-persistence"]
        if s.get("model"):
            cmd += ["--model", s["model"]]
    if not shutil.which(cmd[0]):
        log(f"  summarizer CLI not found: {cmd[0]}")
        return None
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT")}
    rc, out, err = run(cmd, cwd=str(workdir), stdin=prompt, timeout=s.get("timeout_seconds", 900), env=env)
    if rc != 0:
        log(f"  summarizer failed for {c['rel']}: {(err or out).strip()[:200]}")
        return None
    data = extract_json(out)
    if isinstance(data, dict) and "one_liner" not in data:
        if data.get("is_error"):
            log(f"  summarizer error for {c['rel']}: {str(data.get('result'))[:200]}")
            return None
        if isinstance(data.get("structured_output"), dict):
            data = data["structured_output"]
        elif isinstance(data.get("result"), str):
            data = extract_json(data["result"])
    result = valid_summary(data)
    if not result:
        log(f"  summarizer returned unusable output for {c['rel']}")
    return result


# ---------------------------------------------------------------- build entry

def apply_summary(fm, summary):
    for k in ("name", "one_liner", "status", "role", "stack", "keywords", "fits_roles", "showcase_score"):
        fm[k] = summary[k]
    if summary.get("demo_url", "").startswith("http") and not fm.get("confidential"):
        fm.setdefault("links", {})["demo"] = summary["demo_url"]
    fm["needs_summary"] = False


def restore(entry, c):
    """Un-archive an unchanged entry whose source is back, without re-summarizing.

    Its fingerprint still matches, so process() would not run; refresh only what can
    differ: the archived flag, the source path (it may have come back elsewhere) and
    last_synced. A locked entry gets only the flag back.
    """
    fm, text = dict(entry["fm"]), entry["file"].read_text()
    end = text.find("\n---", 4)
    if not text.startswith("---\n") or end == -1:
        return
    fm["archived"] = False
    if not fm.get("locked"):
        sources = dict(fm.get("sources") or {})
        if c["path"]:
            sources["local"] = tilde(c["path"])
        if c["github"]:
            sources["github"] = c["github"]
        fm["sources"] = sources
        fm["last_synced"] = datetime.date.today().isoformat()
    entry["file"].write_text(dump_frontmatter(fm)[:-1] + text[end + 4:])


def process(cfg, c, entry, slug, fp, me, use_ai):
    """Build (slug, text, state) for a new or changed project."""
    workdir = c["path"]
    if workdir is None and use_ai:
        workdir = cached_clone(c["github"])
    facts = collect_facts(workdir, cfg["ignore"], me) if workdir else {}
    gh = c["gh"]
    if gh:
        facts.setdefault("first", gh["created_at"][:10])
        facts.setdefault("last", gh["pushed_at"][:10])
    fm = dict(entry["fm"]) if entry else {}
    fm.setdefault("name", c["rel"].replace("/", " / "))
    fm["slug"] = slug
    fm.setdefault("one_liner", (gh or {}).get("description", ""))
    fm.setdefault("category", c["category"])
    fm["confidential"] = c["confidential"] or bool(fm.get("confidential"))
    fm["period"] = period(facts.get("first"), facts.get("last")) or fm.get("period", "")
    fm.setdefault("stack", [k for k, _ in facts.get("languages", [])])
    for k in ("keywords", "fits_roles"):
        fm.setdefault(k, [])
    fm.setdefault("status", "")
    fm.setdefault("role", "")
    fm.setdefault("showcase_score", 2)
    sources, links = {}, dict(fm.get("links") or {})
    if c["path"]:
        sources["local"] = tilde(c["path"])
    if c["github"]:
        sources["github"] = c["github"]
        if not fm["confidential"]:
            links["repo"] = f"https://github.com/{c['github']}"
        if gh and gh["private"]:
            sources["github_private"] = True
            links.pop("repo", None)
        if gh and gh["homepage"] and not fm["confidential"]:
            links.setdefault("demo", gh["homepage"])
    if fm.get("no_repo_link"):  # owner switch: the repo must never be linked in applications
        links.pop("repo", None)
    fm["sources"], fm["links"] = sources, links
    fm.setdefault("hidden", False)
    fm.setdefault("locked", False)
    fm["archived"] = False
    fm["fingerprint"] = fp
    fm["last_synced"] = datetime.date.today().isoformat()
    summary = summarize(cfg, workdir, c, facts) if (use_ai and workdir) else None
    if summary:
        apply_summary(fm, summary)
    else:
        fm["needs_summary"] = True
    return slug, render_entry(fm, summary, facts, entry["tail"] if entry else ""), \
        ("summarized" if summary else "pending")


# ---------------------------------------------------------------- outputs

def write_index():
    entries = load_entries()
    groups = {}
    for e in entries.values():
        fm = e["fm"]
        if fm.get("hidden"):
            continue
        groups.setdefault(fm.get("category", "personal"), []).append(fm)
    out = ["# Project index", "",
           "Generated by `scripts/sync.py` — do not edit. One line per project; open the linked "
           "file for full detail. `★` is the showcase score (5 = strongest portfolio piece).", ""]
    order = ["personal", "work", "school"]
    for cat in order + sorted(set(groups) - set(order)):
        if cat not in groups:
            continue
        out += [f"## {cat.capitalize()}", ""]
        rows = sorted(groups[cat], key=lambda f: (-int(f.get("showcase_score") or 0), str(f.get("name")).lower()))
        for fm in rows:
            bits = [f"- **[{fm.get('name')}](projects/{fm['slug']}.md)** ★{fm.get('showcase_score', '?')}"]
            if fm.get("one_liner"):
                bits.append(f"— {fm['one_liner']}")
            meta = []
            if fm.get("stack"):
                meta.append("Stack: " + ", ".join(fm["stack"]))
            if fm.get("keywords"):
                meta.append("Keywords: " + ", ".join(fm["keywords"]))
            if fm.get("fits_roles"):
                meta.append("Fits: " + ", ".join(fm["fits_roles"]))
            if fm.get("period"):
                meta.append(str(fm["period"]))
            flags = [n for n in ("confidential", "no_repo_link", "needs_summary", "archived") if fm.get(n)]
            if flags:
                meta.append("[" + ", ".join(flags) + "]")
            out.append(" ".join(bits) + ("  \n  " + " · ".join(meta) if meta else ""))
        out.append("")
    (ROOT / "INDEX.md").write_text("\n".join(out))


def write_instruction_copies():
    if not INSTRUCTIONS.exists():
        return
    text = ("<!-- Generated from docs/assistant-instructions.md by scripts/sync.py. "
            "Edit that file, not this one. -->\n\n" + INSTRUCTIONS.read_text())
    for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        target = ROOT / name
        if not target.exists() or target.read_text() != text:
            target.write_text(text)


def publish(message, push):
    if not (ROOT / ".git").exists():
        return
    run(["git", "-C", str(ROOT), "add", "-A"])
    rc, out, _ = run(["git", "-C", str(ROOT), "status", "--porcelain"])
    if not out.strip():
        return
    rc, _, err = run(["git", "-C", str(ROOT), "commit", "-q", "-m", message])
    if rc != 0:
        log(f"git commit failed: {err.strip()[:200]}")
        return
    log(f"committed: {message}")
    rc, remotes, _ = run(["git", "-C", str(ROOT), "remote"])
    if push and remotes.strip():
        rc, _, err = run(["git", "-C", str(ROOT), "push", "-q"], timeout=180,
                         env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        log("pushed" if rc == 0 else f"git push failed: {err.strip()[:200]}")


# ---------------------------------------------------------------- commands

def cmd_sync(args):
    lock = open(ROOT / ".sync.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another sync is running; exiting")
        return 0
    cfg = load_config()
    PROJECTS.mkdir(exist_ok=True)
    entries = load_entries()
    by_local = {e["fm"].get("sources", {}).get("local"): s for s, e in entries.items()
                if isinstance(e["fm"].get("sources"), dict) and e["fm"]["sources"].get("local")}
    by_gh = {e["fm"]["sources"]["github"].lower(): s for s, e in entries.items()
             if isinstance(e["fm"].get("sources"), dict) and e["fm"]["sources"].get("github")}
    log("scanning sources")
    cands, github_ok = discover(cfg)
    me = my_identity()
    use_ai = not args.no_ai
    jobs, seen, taken, returned = [], set(), set(entries), []
    for c in cands:
        slug = (by_local.get(tilde(c["path"])) if c["path"] else None) or \
               (by_gh.get(c["github"].lower()) if c["github"] else None)
        entry = entries.get(slug) if slug else None
        if not slug:
            base = slugify(c["rel"])
            slug, n = base, 2
            while slug in taken:
                slug, n = f"{base}-{n}", n + 1
            taken.add(slug)
        seen.add(slug)
        if args.only and not any(args.only.lower() in s.lower()
                                 for s in (slug, c["rel"], str(c.get("path") or ""))):
            continue
        if entry and entry["fm"].get("locked"):
            if entry["fm"].get("archived"):
                returned.append((c, entry, slug))  # sync archived it, so sync may restore it
            continue
        fp = fingerprint(c, cfg["ignore"])
        changed = not entry or entry["fm"].get("fingerprint") != fp or args.force
        retry = bool(entry and entry["fm"].get("needs_summary") and use_ai)
        if changed or retry:
            jobs.append((c, entry, slug, fp))  # process() also clears archived
        elif entry["fm"].get("archived"):
            returned.append((c, entry, slug))
    log(f"{len(cands)} projects found, {len(jobs)} new or changed")
    # Backfill: re-summarize unchanged entries written before the write-up and tech-stack
    # sections existed, a few per run, strongest projects first.
    limit = args.backfill if args.backfill is not None else \
        int(cfg["summarizer"].get("backfill_per_run", 5))
    if use_ai and limit > 0:
        queued = {slug for _, _, slug, _ in jobs}
        old = []
        for c in cands:
            slug = (by_local.get(tilde(c["path"])) if c["path"] else None) or \
                   (by_gh.get(c["github"].lower()) if c["github"] else None)
            e = entries.get(slug) if slug else None
            if not e or slug in queued or e["fm"].get("locked") or e["fm"].get("hidden") \
                    or e["fm"].get("needs_summary") or e["has_writeup"]:
                continue
            if args.only and not any(args.only.lower() in s.lower()
                                     for s in (slug, c["rel"], str(c.get("path") or ""))):
                continue
            old.append((-int(e["fm"].get("showcase_score") or 0), slug, c, e))
        old.sort(key=lambda t: t[:2])
        for _, slug, c, e in old[:limit]:
            jobs.append((c, e, slug, e["fm"].get("fingerprint") or fingerprint(c, cfg["ignore"])))
        if old:
            log(f"backfill: {min(limit, len(old))} of {len(old)} entries without a write-up")
    stats = Counter()
    if args.dry_run:
        for c, entry, slug, _ in jobs:
            print(("new     " if not entry else "changed ") + slug)
        for _, _, slug in returned:
            print("restore " + slug)
        return 0
    for c, entry, slug in returned:
        restore(entry, c)
        stats["restored"] += 1
        log(f"  restored (source found again): {slug}")
        CHANGED.append(f"restored: {slug}")
    workers = max(1, int(cfg["summarizer"].get("parallel", 3))) if use_ai else 4
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        futs = {pool.submit(process, cfg, c, entry, slug, fp, me, use_ai): (slug, entry)
                for c, entry, slug, fp in jobs}
        for fut in concurrent.futures.as_completed(futs):
            slug, entry = futs[fut]
            try:
                slug, text, state = fut.result()
            except Exception as e:
                log(f"  ERROR {slug}: {e}")
                stats["errors"] += 1
                continue
            (PROJECTS / f"{slug}.md").write_text(text)
            stats["new" if not entry else "updated"] += 1
            stats[state] += 1
            log(f"  {'new' if not entry else 'updated'}: {slug} ({state})")
            CHANGED.append(f"{'new' if not entry else 'updated'}: {slug}")
    if not args.only:
        for slug, e in entries.items():
            src = e["fm"].get("sources")
            if slug in seen or not isinstance(src, dict) or e["fm"].get("archived"):
                continue
            gone = (not expand(src["local"]).exists()) if src.get("local") else \
                   (github_ok and bool(src.get("github")))
            if gone:
                text = e["file"].read_text().replace('archived: false', 'archived: true', 1)
                e["file"].write_text(text)
                stats["archived"] += 1
                log(f"  archived (source no longer found): {slug}")
                CHANGED.append(f"archived: {slug}")
    write_index()
    write_instruction_copies()
    summary = ", ".join(f"{v} {k}" for k, v in sorted(stats.items())) or "no changes"
    log(f"done: {summary}")
    if os.environ.get("JOB_PHONE_FILE"):  # list for the phone push (assistant/scripts/run_job.py)
        Path(os.environ["JOB_PHONE_FILE"]).write_text(
            "\n".join([summary + "."] + [f"- {c}" for c in CHANGED[:40]]))
    publish(f"sync: {summary}", push=not args.no_push)
    return 0


def cmd_status(args):
    entries = load_entries()
    print(f"{len(entries)} projects in {tilde(PROJECTS)}")
    for slug, e in sorted(entries.items(), key=lambda kv: (kv[1]["fm"].get("category", ""), kv[0])):
        fm = e["fm"]
        flags = " ".join(n for n in ("confidential", "hidden", "locked", "no_repo_link", "archived", "needs_summary") if fm.get(n))
        print(f"  {fm.get('category', '?'):9} ★{fm.get('showcase_score', '?')} {slug:45} {fm.get('period', ''):22} {flags}")
    return 0


def cmd_pending(args):
    pend = [e["fm"] for e in load_entries().values() if e["fm"].get("needs_summary")]
    if not pend:
        print("No entries need a summary.")
        return 0
    print(f"{len(pend)} entries need a summary. For each: read the project at the path, write the "
          f"JSON described in scripts/prompts/summarize.md to a file, then run\n"
          f"  python3 scripts/sync.py apply-summary <slug> <json-file>\n")
    for fm in pend:
        src = fm.get("sources") or {}
        where = src.get("local") or (f"https://github.com/{src['github']}" if src.get("github") else "?")
        print(f"  {fm['slug']:45} {where}{'  [confidential]' if fm.get('confidential') else ''}")
    return 0


def cmd_apply_summary(args):
    entries = load_entries()
    if args.slug not in entries:
        print(f"no such entry: {args.slug}", file=sys.stderr)
        return 1
    summary = valid_summary(extract_json(Path(args.json_file).read_text()))
    if not summary:
        print("JSON does not match the summary schema (see scripts/prompts/summarize.md)", file=sys.stderr)
        return 1
    e = entries[args.slug]
    fm = e["fm"]
    _, _, gen, tail = parse_entry(e["file"].read_text())
    apply_summary(fm, summary)
    text = render_entry(fm, summary, {}, tail)
    m = re.search(r"## Facts \(collected automatically\)\n.*", gen, re.S)
    if m:
        text = text.replace("## Facts (collected automatically)\n\n", m.group(0).rstrip("\n") + "\n", 1)
    e["file"].write_text(text)
    write_index()
    print(f"updated {args.slug}")
    return 0


def cmd_add_source(args):
    path = expand(args.path)
    if not path.is_dir():
        print(f"not a folder: {path}", file=sys.stderr)
        return 1
    raw = json.loads(CONFIG.read_text())
    for s in raw["sources"]:
        if s.get("path") and expand(s["path"]) == path:
            print(f"already a source: {tilde(path)}")
            return 0
    src = {"type": "single" if args.single else "folder", "path": tilde(path), "category": args.category}
    if args.confidential:
        src["confidential"] = True
    if args.exclude:
        src["exclude"] = args.exclude
    if args.documents:
        src["documents"] = True
    raw["sources"].append(src)
    CONFIG.write_text(json.dumps(raw, indent=2) + "\n")
    kind = "one project" if args.single else "each sub-folder that looks like a project"
    print(f"added {tilde(path)} ({kind}, category {args.category}). Run: python3 scripts/sync.py sync")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("sync", help="scan sources and update entries")
    s.add_argument("--no-ai", action="store_true", help="collect facts only, leave summaries pending")
    s.add_argument("--force", action="store_true", help="re-process even if unchanged")
    s.add_argument("--only", help="only projects whose slug/path contains this text")
    s.add_argument("--backfill", type=int, metavar="N",
                   help="re-summarize up to N unchanged entries that lack a write-up "
                        "(default: summarizer.backfill_per_run in sources.json, 5; 0 = off)")
    s.add_argument("--no-push", action="store_true")
    s.add_argument("--dry-run", action="store_true", help="list what would change")
    s.set_defaults(fn=cmd_sync)
    sub.add_parser("status", help="list all entries").set_defaults(fn=cmd_status)
    sub.add_parser("pending", help="list entries that still need an AI summary").set_defaults(fn=cmd_pending)
    a = sub.add_parser("apply-summary", help="write a summary JSON into an entry")
    a.add_argument("slug")
    a.add_argument("json_file")
    a.set_defaults(fn=cmd_apply_summary)
    d = sub.add_parser("add-source", help="add a folder to sources.json")
    d.add_argument("path")
    d.add_argument("--category", default="personal", choices=["personal", "school", "work"])
    d.add_argument("--single", action="store_true", help="the folder itself is one project")
    d.add_argument("--confidential", action="store_true")
    d.add_argument("--exclude", nargs="*", default=[])
    d.add_argument("--documents", action="store_true",
                   help="also count reports, slides, screenshots and BI workbooks as project files")
    d.set_defaults(fn=cmd_add_source)
    args = ap.parse_args()
    if not args.cmd:
        args = ap.parse_args(["sync"])
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
