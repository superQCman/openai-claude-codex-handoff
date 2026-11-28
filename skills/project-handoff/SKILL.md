---
name: project-handoff
description: Resume a project task from a shared HANDOFF.md or save a verified milestone for another coding session. Use when asked to continue or save a Codex and Claude Code project handoff.
---

# Project handoff

- Locate `HANDOFF.md` in the current project root. If the project has no handoff file, explain that setup is needed, or create it when the user requests setup and the project root is clear.
- To resume, read the latest entries relevant to the requested task and verify the current files or diff. Start from the next uncompleted step within the user's current request. If no task is specified and several are plausible, surface the relevant next steps for the user to choose.
- To save, reread recent entries and append a compact milestone with the date, source tool, task, decisions, affected paths, verified results, blockers, and next step. Preserve prior entries and keep credentials and raw chat transcripts out of the file.
- When a user starts a task with this skill, resume relevant context and save the milestone after the work. A Codex delegate returns its findings to Codex for verification and handoff.
