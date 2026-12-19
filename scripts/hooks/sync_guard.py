#!/usr/bin/env python3
"""Hooks that keep the assistant workspace synced via the sync-workspace skill.
Supports Claude Code (.claude/settings.json), Codex (.codex/hooks.json) and Antigravity CLI `agy` (.agents/hooks.json).

Usage (reads the hook's JSON payload on stdin):
  sync_guard.py stop               Claude Code and Codex Stop: after STOP_EVERY unsynced prompts, block the
                                   stop once and ask the agent to run sync-workspace in-session.
  sync_guard.py session-end        Claude Code SessionEnd: if prompts are still unsynced, spawn a
                                   detached headless `claude -p` that syncs the transcript.
  sync_guard.py agy-stop           agy Stop: same nudge as `stop`; also registers the conversation.
  sync_guard.py agy-session-start  agy SessionStart (agy has no session-end event): headless-sync
                                   any earlier registered agy conversation left with unsynced prompts.

Claude and agy signal a sync through a skill call or SKILL.md read. Codex uses
the write confirmation from scripts/assistant.py log --synced (Codex and Claude Code).
State and headless logs live in ~/.claude/assistant-sync/ (outside the workspace).
Set ASSISTANT_SYNC_HEADLESS=1 to disable (the headless run sets it to avoid recursion).
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STOP_EVERY = int(os.environ.get("SYNC_GUARD_STOP_EVERY", "4"))
MAX_TRANSCRIPT_CHARS = 150_000
STATE_DIR = Path.home() / ".claude" / "assistant-sync"
AGY_REGISTRY = STATE_DIR / "agy-conversations.json"
WORKSPACE = Path(__file__).resolve().parents[2]
SYNC_MARKER = "=== NOT YET SYNCED (everything below) ==="
NUDGE = (
    "[sync-guard] {n} prompts since the last workspace sync. If this conversation produced a "
    "decision, preference, task, correction, or reusable how-to, run the sync-workspace skill now "
    "and report its changelog in one line per file. If nothing durable came up, stop with no comment."
)


# ---------- transcript parsing (Claude Code, Codex and agy formats) ----------

def _claude_prompt(entry):
    if entry.get("isMeta"):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
    if not isinstance(content, str) or not content.strip():
        return None
    if content.lstrip().startswith(("<command-name>", "<local-command", "<command-message>")):
        return None
    return content


def _is_sync_call(name, args):
    """A skill invocation of sync-workspace, or a read of its SKILL.md (how agy loads skills)."""
    name, blob = (name or "").lower(), json.dumps(args)
    if "skill" in name:
        return "sync-workspace" in blob
    if re.search(r"read|view", name):
        return "sync-workspace/SKILL.md" in blob
    return False


def _edit_target(name, args):
    if not re.search(r"write|edit|replace", name or "", re.I):
        return None
    for k in ("file_path", "TargetFile", "Path", "path", "AbsolutePath"):
        if isinstance(args, dict) and args.get(k):
            return f"{name} {str(args[k]).strip(chr(34))}"
    return name


def _is_synced_log(command):
    if isinstance(command, list):
        command = " ".join(command)
    return isinstance(command, str) and "assistant.py" in command and "--synced" in command


def _sync_confirmed(output):
    """The CLI's own confirmation line. A later command can change the shell exit code."""
    return re.search(r"^Logged to notes/daily/\d{4}-\d{2}-\d{2}\.md \[sync-workspace\]\r?$",
                     output or "", re.MULTILINE) is not None


def _codex_sync_saved(item):
    return _is_synced_log(item.get("command") or []) and _sync_confirmed(item.get("aggregated_output"))


def _tool_result_text(block):
    content = block.get("content")
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return content if isinstance(content, str) else ""


def _records(transcript_path):
    try:
        with open(transcript_path, encoding="utf-8") as lines:
            for line in lines:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # the writer may still be appending the last line
                if isinstance(record, dict):
                    yield record
    except (OSError, TypeError):
        return


def parse(transcript_path):
    """Return (events, prompt_count, prompts_since_sync, sync_event_index)."""
    events, prompts, since_sync, sync_idx = [], 0, 0, -1

    def add_prompt(text):
        nonlocal prompts, since_sync
        prompts += 1
        since_sync += 1
        events.append(("USER", text))

    def add_sync():
        nonlocal since_sync, sync_idx
        since_sync = 0
        sync_idx = len(events)
        events.append(("SYNC", "sync-workspace ran here"))

    def add_tool(name, args):
        if _is_sync_call(name, args):
            add_sync()
        else:
            target = _edit_target(name, args)
            if target:
                events.append(("TOOL", target))

    # Some rollouts mirror the same prompt as both a legacy and a completed
    # event. Pair those within a turn, but count repeated requests separately.
    unmatched = {}
    pending_logs = set()  # Claude Code tool_use ids of `assistant.py log --synced` calls
    for e in _records(transcript_path):
        t = e.get("type")
        if t == "event_msg":  # Codex. response_item messages can also be injected context.
            payload = e.get("payload") or {}
            kind = payload.get("type")
            item = (payload.get("item") or {}) if kind == "item_completed" else payload
            if kind == "task_started":
                unmatched.clear()
            elif item.get("type") in ("UserMessage", "user_message"):
                if kind == "user_message":
                    text = payload.get("message") or ""
                else:
                    text = "\n".join(c.get("text", "") for c in item.get("content") or []
                                     if isinstance(c, dict) and c.get("type") == "text")
                other = "item_completed" if kind == "user_message" else "user_message"
                if unmatched.get((other, text), 0):
                    unmatched[other, text] -= 1
                else:
                    unmatched[kind, text] = unmatched.get((kind, text), 0) + 1
                    add_prompt(text)
            elif item.get("type") in ("CommandExecution", "exec_command_end"):
                if _codex_sync_saved(item):
                    add_sync()
        elif t == "user":  # Claude Code
            for b in (e.get("message") or {}).get("content") or []:
                if (isinstance(b, dict) and b.get("type") == "tool_result"
                        and b.get("tool_use_id") in pending_logs and _sync_confirmed(_tool_result_text(b))):
                    pending_logs.discard(b["tool_use_id"])
                    add_sync()
            text = _claude_prompt(e)
            if text is not None:
                add_prompt(text)
        elif t == "assistant":
            for b in (e.get("message") or {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    events.append(("ASSISTANT", b["text"]))
                elif b.get("type") == "tool_use":
                    args = b.get("input") or {}
                    if b.get("name") == "Bash" and _is_synced_log(args.get("command")):
                        pending_logs.add(b.get("id"))
                    add_tool(b.get("name"), args)
        elif t == "USER_INPUT" and e.get("source", "").startswith("USER"):  # agy
            text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "",
                          str(e.get("content", "")), flags=re.S)
            text = re.sub(r"</?USER_REQUEST>", "", text).strip()
            if text:
                add_prompt(text)
        elif t == "PLANNER_RESPONSE":
            if str(e.get("content", "")).strip():
                events.append(("ASSISTANT", e["content"]))
            for call in e.get("tool_calls") or []:
                add_tool(call.get("name"), call.get("args") or {})
    return events, prompts, since_sync, sync_idx


# ---------- state ----------

def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def save_json(path, data):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data))


def cleanup_old(days=14):
    cutoff = time.time() - days * 86400
    for p in STATE_DIR.glob("*"):
        try:
            if p != AGY_REGISTRY and p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


# ---------- shared actions ----------

def nudge_if_due(sid, transcript):
    """Return the nudge text if STOP_EVERY unsynced prompts piled up since the last nudge."""
    _, prompts, since_sync, _ = parse(transcript)
    state_file = STATE_DIR / f"{sid}.json"
    state = load_json(state_file, {})
    # a headless sync (e.g. at an earlier SessionEnd before /resume) covered prompts up to this count
    since_sync = min(since_sync, prompts - state.get("headless_synced_at", 0))
    if since_sync < STOP_EVERY or prompts - state.get("last_nudge_at", 0) < STOP_EVERY:
        return None
    state["last_nudge_at"] = prompts
    save_json(state_file, state)
    return NUDGE.format(n=since_sync)


def render(events, sync_idx):
    out = []
    for i, (role, text) in enumerate(events):
        if sync_idx >= 0 and i == sync_idx + 1:
            out.append(SYNC_MARKER)
        out.append(f"[{role}] {text}")
    if sync_idx < 0:
        out.insert(0, SYNC_MARKER)
    body = "\n\n".join(out)
    if len(body) > MAX_TRANSCRIPT_CHARS:
        body = "[...older conversation truncated...]\n\n" + body[-MAX_TRANSCRIPT_CHARS:]
    return body


def headless_sync(sid, transcript, origin):
    """Spawn a detached `claude -p` that runs sync-workspace on the transcript. Returns True if spawned."""
    events, prompts, since_sync, sync_idx = parse(transcript)
    state_file = STATE_DIR / f"{sid}.json"
    state = load_json(state_file, {})
    if since_sync < 1 or prompts <= state.get("headless_synced_at", 0):
        return False
    state["headless_synced_at"] = prompts
    save_json(state_file, state)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_old()
    convo = STATE_DIR / f"{sid}-conversation.txt"
    convo.write_text(render(events, sync_idx), encoding="utf-8")
    prompt = (
        f"A {origin} session in {WORKSPACE} has ended. Its conversation is on stdin. "
        "Run the sync-workspace skill on it. Only the part after "
        f"'{SYNC_MARKER}' still needs syncing; use earlier parts for context only. "
        "If nothing durable is there, change no files. Finish with the changelog."
    )
    env = dict(os.environ, ASSISTANT_SYNC_HEADLESS="1")
    with open(convo, "rb") as stdin, open(STATE_DIR / f"{sid}.log", "ab") as log:
        subprocess.Popen(
            ["claude", "-p", prompt, "--model", "sonnet", "--permission-mode", "acceptEdits",
             "--allowedTools", "Skill Read Edit Write Glob Grep Bash(python3 scripts/assistant.py *)"],
            cwd=WORKSPACE, stdin=stdin, stdout=log, stderr=log, env=env, start_new_session=True,
        )
    return True


# ---------- Claude Code events ----------

def on_stop(p):
    if p.get("stop_hook_active"):
        return
    reason = nudge_if_due(p.get("session_id", "unknown"), p.get("transcript_path"))
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


def on_session_end(p):
    headless_sync(p.get("session_id", "unknown"), p.get("transcript_path"),
                  f"Claude Code (end reason: {p.get('reason', 'unknown')})")


# ---------- agy events (camelCase payloads) ----------

def on_agy_stop(p):
    cid, transcript = p.get("conversationId", "unknown"), p.get("transcriptPath")
    if transcript:
        reg = load_json(AGY_REGISTRY, {})
        reg.setdefault(cid, {})["transcript"] = transcript
        save_json(AGY_REGISTRY, reg)
    reason = None
    if not p.get("continuationActive") and p.get("terminationReason", "NO_TOOL_CALL") == "NO_TOOL_CALL":
        reason = nudge_if_due(f"agy-{cid}", transcript)
    print(json.dumps({"decision": "continue", "reason": reason} if reason else {"decision": "stop"}))


def on_agy_session_start(p):
    current = p.get("conversationId")
    reg = load_json(AGY_REGISTRY, {})
    for cid, info in list(reg.items()):
        path = info.get("transcript")
        if cid == current or not path or not os.path.exists(path):
            if path and not os.path.exists(path):
                reg.pop(cid, None)
            continue
        mtime = os.path.getmtime(path)
        if info.get("caught_up_mtime") == mtime:
            continue
        headless_sync(f"agy-{cid}", path, "Antigravity CLI (agy)")
        info["caught_up_mtime"] = mtime
    save_json(AGY_REGISTRY, reg)
    print("{}")


def main():
    if os.environ.get("ASSISTANT_SYNC_HEADLESS") or len(sys.argv) != 2:
        if sys.argv[1:2] in (["agy-stop"], ["agy-session-start"]):
            print("{}")
        return
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        payload = {}
    handlers = {"stop": on_stop, "session-end": on_session_end,
                "agy-stop": on_agy_stop, "agy-session-start": on_agy_session_start}
    handlers.get(sys.argv[1], lambda _: None)(payload)


if __name__ == "__main__":
    main()
