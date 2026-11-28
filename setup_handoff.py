#!/usr/bin/env python3

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import json
import shlex
import stat
import sys
import tempfile

import handoff_hook


SOURCE = Path(__file__).resolve().parent
START = b"<!-- openai-claude-codex-handoff:start -->"
END = b"<!-- openai-claude-codex-handoff:end -->"
HANDOFF_SKILL = "project-handoff"
DELEGATE_SKILL = "delegate-to-claude-code"


@dataclass(frozen=True)
class Update:
    path: Path
    previous: bytes | None
    content: bytes


def read_existing(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def within(root, relative):
    path = root / relative
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"Path points outside the target directory: {path}")
    return path


def write(update):
    path = update.path
    if update.previous == update.content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".handoff-", delete=False) as file:
        pending = Path(file.name)
        try:
            file.write(update.content)
            file.flush()
            if read_existing(path) != update.previous:
                raise ValueError(f"File changed during setup: {path}")
            mode = stat.S_IMODE(path.stat().st_mode) if update.previous is not None else 0o644
            pending.chmod(mode)
            if update.previous is None:
                os.link(pending, path)
            else:
                pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    print(path)


def guidance(path, template):
    original = read_existing(path)
    content = original or b""
    if START in content or END in content:
        start = content.find(START)
        end = content.find(END)
        if start < 0 or end < start or content.count(START) != 1 or content.count(END) != 1:
            raise ValueError(f"Invalid handoff markers in {path}")
        updated = content[:start] + START + b"\n" + template + END + content[end + len(END):]
    elif template.strip() in content:
        updated = content
    else:
        prefix = content + (b"\n" if content.endswith(b"\n") else b"\n\n") if content else b""
        updated = prefix + START + b"\n" + template + END + b"\n"
    return Update(path, original, updated)


def skill_updates(root, name):
    source = SOURCE / "skills" / name
    updates = []
    for file in sorted(source.rglob("*")):
        if not file.is_file() or "__pycache__" in file.parts or file.suffix == ".pyc":
            continue
        target = within(root, Path(name) / file.relative_to(source))
        content = file.read_bytes()
        previous = read_existing(target)
        if previous is not None and previous != content:
            raise ValueError(f"A different installed skill file already exists: {target}")
        updates.append(Update(target, previous, content))
    return updates


def init(project, with_delegate):
    if not project.is_dir():
        raise ValueError(f"Project directory does not exist: {project}")
    updates = [
        guidance(within(project, name), (SOURCE / "templates" / name).read_bytes())
        for name in ("AGENTS.md", "CLAUDE.md")
    ]
    handoff = within(project, "HANDOFF.md")
    if read_existing(handoff) is None:
        updates.append(Update(handoff, None, (SOURCE / "templates" / "HANDOFF.md").read_bytes()))
    updates.extend(skill_updates(within(project, ".agents/skills"), HANDOFF_SKILL))
    updates.extend(skill_updates(within(project, ".claude/skills"), HANDOFF_SKILL))
    if with_delegate:
        updates.extend(skill_updates(within(project, ".agents/skills"), DELEGATE_SKILL))
    for update in updates:
        write(update)


def install_skills(with_delegate):
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser().resolve() / "skills"
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser().resolve() / "skills"
    updates = skill_updates(codex, HANDOFF_SKILL) + skill_updates(claude, HANDOFF_SKILL)
    if with_delegate:
        updates.extend(skill_updates(codex, DELEGATE_SKILL))
    for update in updates:
        write(update)


def hook_update(path, runner, tool):
    previous = read_existing(path)
    data = json.loads(previous) if previous is not None else {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    hooks = data.setdefault("hooks", {})
    command = shlex.join([sys.executable, str(runner), tool])
    changed = False
    for event in handoff_hook.EVENTS:
        groups = hooks.setdefault(event, [])
        matches = (
            hook.get("command") == command
            for group in groups
            for hook in group.get("hooks", [])
        )
        if not any(matches):
            groups.append({"hooks": [{"type": "command", "command": command, "timeout": 4}]})
            changed = True
    content = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode() if changed else previous
    return Update(path, previous, content)


def enable_auto():
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser().resolve()
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser().resolve()
    runner = home / ".local/share/openai-claude-codex-handoff/handoff_hook.py"
    updates = [
        Update(runner, read_existing(runner), (SOURCE / runner.name).read_bytes()),
        hook_update(codex / "hooks.json", runner, "codex"),
        hook_update(claude / "settings.json", runner, "claude"),
    ]
    for update in updates:
        write(update)
    print("Start both tools in the same directory. Review the new Codex hooks in /hooks once.")


def main():
    parser = argparse.ArgumentParser(description="Install shared Codex and Claude Code project handoffs.")
    commands = parser.add_subparsers(dest="command", required=True)
    init_parser = commands.add_parser("init", help="Set up handoff rules and skills in a project.")
    init_parser.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    skills_parser = commands.add_parser("install-skills", help="Install the manual handoff skill for the current user.")
    commands.add_parser("enable-auto", help="Install automatic pairing hooks for the current user.")
    status_parser = commands.add_parser("status", help="Show whether both tools have opened a directory.")
    status_parser.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    for command in (init_parser, skills_parser):
        command.add_argument("--with-delegate", action="store_true", help="Also install the Codex delegation skill.")
    options = parser.parse_args()
    try:
        if options.command == "init":
            project = options.project.expanduser().resolve()
            init(project, options.with_delegate)
        elif options.command == "install-skills":
            install_skills(options.with_delegate)
        elif options.command == "enable-auto":
            enable_auto()
        else:
            project = options.project.expanduser().resolve()
            state = handoff_hook.read_state(handoff_hook.state_path(project))
            print("Paired" if len(state["seen"]) == 2 else "Waiting for both tools")
            print("Detected tools:", ", ".join(handoff_hook.TOOLS[tool] for tool in state["seen"]) or "none")
    except (OSError, ValueError, TypeError, AttributeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
