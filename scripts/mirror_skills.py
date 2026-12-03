#!/usr/bin/env python3
"""Copy the job-hunt skills from the project database into this workspace's .agents/skills/.

Why: agy (Antigravity CLI) does not follow per-skill symlinks, so the skills that live in
~/Desktop/centralized_projects/skills/ need real copies here. Claude Code and agy then both see
them in this folder. (In centralized_projects itself, .agents/skills -> ../skills works for both.)

Usage:
    mirror_skills.py            copy new or changed skills (refuses to overwrite a copy that was
                                edited by hand; edit the source in centralized_projects instead)
    mirror_skills.py --check    report copies that are missing or out of date; exit 1 if any
    mirror_skills.py --force    overwrite hand-edited copies too

Each copy holds a `.mirrored-from` file. Folders without it are never touched.
Standard library only.
"""
import argparse
import filecmp
import shutil
import sys
from pathlib import Path

SRC = Path.home() / "Desktop" / "centralized_projects" / "skills"
DST = Path(__file__).resolve().parent.parent / ".agents" / "skills"
MARK = ".mirrored-from"


def files(d):
    return sorted(p.relative_to(d) for p in d.rglob("*") if p.is_file() and p.name not in (MARK, ".DS_Store"))


def state(src, dst):
    """'missing', 'same', 'outdated' (source newer), 'edited' (copy changed by hand), 'foreign'."""
    if dst.is_symlink():
        return "missing"  # old per-skill symlink: replace it
    if not dst.exists():
        return "missing"
    if not (dst / MARK).exists():
        return "foreign"
    sf, df = files(src), files(dst)
    if sf == df and all(filecmp.cmp(src / f, dst / f, shallow=False) for f in sf):
        return "same"
    synced = (dst / MARK).stat().st_mtime
    if any((dst / f).stat().st_mtime > synced + 1 for f in df):
        return "edited"
    return "outdated"


def copy(src, dst):
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".DS_Store"))
    (dst / MARK).write_text(f"{src}\nGenerated copy: edit the source above, then run scripts/mirror_skills.py\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    bad = 0
    for src in sorted(p for p in SRC.iterdir() if (p / "SKILL.md").exists()):
        dst = DST / src.name
        s = state(src, dst)
        if s == "same":
            continue
        if s == "foreign":
            print(f"skip {src.name}: {dst} is a workspace skill, not a mirror")
            continue
        if a.check:
            print(f"{s}: {src.name}")
            bad += 1
        elif s == "edited" and not a.force:
            print(f"REFUSED {src.name}: the copy was edited by hand. Move the edits to {src}/, then rerun (or --force)")
            bad += 1
        else:
            copy(src, dst)
            print(f"{'added' if s == 'missing' else 'updated'} {src.name}")
    print("done: " + ("skill copies up to date" if not bad else f"{bad} skill copy problem(s)"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
