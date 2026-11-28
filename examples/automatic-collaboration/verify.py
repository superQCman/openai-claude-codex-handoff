#!/usr/bin/env python3

import argparse
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import handoff_hook as hook


def has_verified_sequence(notes, seen_revisions):
    headings = list(hook.HEADING.finditer(notes))
    expected = ("Codex", "Claude Code", "Codex")
    phase = 0
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(notes)
        revision = hook.digest(notes[heading.start():end].strip())
        if heading.group(1) == expected[phase] and (phase == 2 or revision in seen_revisions):
            phase += 1
            if phase == len(expected):
                return True
    return False


def main():
    parser = argparse.ArgumentParser(description="Verify the three-stage automatic collaboration example.")
    parser.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    project = parser.parse_args().project.expanduser().resolve()
    state = hook.read_state(hook.state_path(project))
    if set(state["seen"]) != set(hook.TOOLS):
        raise SystemExit("未配对：请确认 Codex 和 Claude Code 都在案例目录运行过。")
    print("通过：两个工具已在同一目录配对。", flush=True)

    try:
        notes = (project / "HANDOFF.md").read_text()
    except FileNotFoundError:
        raise SystemExit("缺少案例交接文件 HANDOFF.md。") from None
    if not has_verified_sequence(notes, set(state["sessions"].values())):
        raise SystemExit("未验证完整接力：请完成 Codex 定位、Claude Code 修复和 Codex 验收，并确认钩子已检测到双方的更新。")
    print("通过：双方钩子检测到对方的更新，交接顺序为 Codex → Claude Code → Codex。", flush=True)

    result = subprocess.run([sys.executable, "-m", "unittest", "-v", "test_rectangle"], cwd=project)
    if result.returncode:
        raise SystemExit("测试未通过，案例尚未完成。")
    print("自动协同验证成功。")


if __name__ == "__main__":
    main()
