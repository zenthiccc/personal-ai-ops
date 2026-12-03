---
name: knowledge-and-tasks
description: >-
  Use this skill when the user wants to capture notes, manage tasks or to-dos,
  log daily entries, search their personal knowledge base, or update long-term memory.
---

# Knowledge Base, Notes & Task Management

Follow this workflow to manage `you`'s tasks, notes, and persistent memory in `/Users/you/Desktop/assistant`.

## Quick CLI Commands
Use [assistant.py](../../../scripts/assistant.py) for fast operations:
- **Status overview**: `python3 scripts/assistant.py status`
- **Add a task**: `python3 scripts/assistant.py add-task "Task description" --section "Inbox / Next Up"`
- **Complete a task**: `python3 scripts/assistant.py done-task "substring match"`
- **Log to today's daily note**: `python3 scripts/assistant.py log "Quick note or update"`
- **Search notes & tasks**: `python3 scripts/assistant.py search "query"`

## File Conventions
1. **Tasks (`tasks/TODO.md`)**:
   - Keep tasks grouped under `## In Progress`, `## Inbox / Next Up`, `## Recurring & Scheduled`, and `## Completed`.
   - Prefix completed items with `[YYYY-MM-DD]`.
2. **Daily Notes (`notes/daily/YYYY-MM-DD.md`)**:
   - Use for chronological capture, meeting notes, and daily summaries.
3. **Topic Notes (`notes/topics/<slug>.md`)**:
   - Use for evergreen knowledge, project specs, or reference lists.
   - Register every new topic note in [INDEX.md](../../../notes/INDEX.md).
4. **Long-Term Memory (`memory/MEMORY.md`)**:
   - Whenever the user states a standing preference, personal workflow, or key project fact, add or update it concisely in `memory/MEMORY.md`.
