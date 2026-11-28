#!/usr/bin/env python3
"""Pair local Codex and Claude Code sessions working in the same directory."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile


TOOLS = {"codex": "Codex", "claude": "Claude Code"}
EVENTS = ("SessionStart", "UserPromptSubmit")
TAIL_BYTES = 32_768
HEADING = re.compile(r"^## \d{4}-\d{2}-\d{2}[^\n]*? · (Codex|Claude Code) · [^\n]+", re.M)
RULE = (
    "Shared HANDOFF.md enabled. Read relevant notes for project work. "
    "At milestones append '## YYYY-MM-DD · {tool} · Task' with changes, checks and next step."
)
TEMPLATE = (
    "# 项目交接\n\n"
    "<!-- 追加带日期、来源和任务标题的简短里程碑。记录改动、验证和下一步。 -->\n"
)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def state_path(project, state_root=None):
    if state_root is None:
        state_root = Path.home() / ".local/state/openai-claude-codex-handoff"
    return state_root / (digest(str(project)) + ".json")


def read_state(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {"seen": [], "sessions": {}}


def save_state(path, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(state, file, separators=(",", ":"))
            file.flush()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def latest_peer(handoff, peer):
    if handoff.is_symlink():
        return ""
    try:
        with handoff.open("rb") as file:
            size = os.fstat(file.fileno()).st_size
            file.seek(max(0, size - TAIL_BYTES))
            tail = file.read(TAIL_BYTES).decode("utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    entries = list(HEADING.finditer(tail))
    for index in range(len(entries) - 1, -1, -1):
        heading = entries[index]
        if heading.group(1) == peer:
            end = entries[index + 1].start() if index + 1 < len(entries) else len(tail)
            return digest(tail[heading.start():end].strip())
    return ""


def handle(tool, event, state_root=None):
    name = event.get("hook_event_name")
    session = event.get("session_id")
    cwd = event.get("cwd")
    if name not in EVENTS or not isinstance(session, str) or not session or not isinstance(cwd, str):
        return ""
    project = Path(cwd).resolve()
    if project in (Path.home().resolve(), Path("/")) or not project.is_dir():
        return ""

    path = state_path(project, state_root)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read_state(path)
        if tool not in state["seen"]:
            state["seen"].append(tool)
            save_state(path, state)
        if len(state["seen"]) < len(TOOLS):
            return ""

        handoff = project / "HANDOFF.md"
        try:
            with open(os.open(handoff, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                file.write(TEMPLATE)
        except FileExistsError:
            pass
        if handoff.is_symlink() or not handoff.is_file():
            return ""

        key = digest(f"{tool}:{session}")
        sessions = state["sessions"]
        previous = sessions.get(key)
        peer = TOOLS["claude" if tool == "codex" else "codex"]
        revision = latest_peer(handoff, peer)
        messages = []
        if previous is None:
            messages.append(RULE.format(tool=TOOLS[tool]))
        elif revision and revision != previous:
            messages.append(f"{peer} updated HANDOFF.md. Read its latest relevant milestone.")
        if not messages:
            return ""
        sessions.pop(key, None)
        sessions[key] = revision
        state["sessions"] = dict(list(sessions.items())[-64:])
        save_state(path, state)
        return " ".join(messages)


def main():
    tool = sys.argv[1] if len(sys.argv) == 2 else ""
    if tool not in TOOLS:
        raise SystemExit("Usage: handoff_hook.py codex|claude")
    try:
        event = json.load(sys.stdin)
        message = handle(tool, event) if isinstance(event, dict) else ""
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        return
    if message:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": event["hook_event_name"],
            "additionalContext": message,
        }}))


if __name__ == "__main__":
    main()
