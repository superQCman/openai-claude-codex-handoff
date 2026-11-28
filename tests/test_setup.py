from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import deploy_claude_openai as launcher
import handoff_hook as hook
import setup_handoff as handoff


class HandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_init_preserves_notes_and_is_repeatable(self):
        (self.project / "AGENTS.md").write_text("# Existing Codex rules\n")
        (self.project / "CLAUDE.md").write_text("# Existing Claude rules")
        (self.project / "HANDOFF.md").write_text("# Existing handoff\n")

        handoff.init(self.project, with_delegate=True)
        originals = {p: p.read_bytes() for p in self.project.rglob("*") if p.is_file()}
        handoff.init(self.project, with_delegate=True)

        self.assertEqual(originals, {p: p.read_bytes() for p in self.project.rglob("*") if p.is_file()})
        self.assertEqual((self.project / "HANDOFF.md").read_text(), "# Existing handoff\n")
        for name, header in (("AGENTS.md", "# Existing Codex rules"), ("CLAUDE.md", "# Existing Claude rules")):
            guidance = (self.project / name).read_bytes()
            self.assertTrue(guidance.startswith(header.encode()))
            self.assertEqual(guidance.count(handoff.START), 1)
        codex = self.project / ".agents/skills/project-handoff/SKILL.md"
        claude = self.project / ".claude/skills/project-handoff/SKILL.md"
        self.assertEqual(codex.read_bytes(), claude.read_bytes())
        self.assertTrue((self.project / ".agents/skills/delegate-to-claude-code/scripts/run_claude.py").is_file())

    def test_conflicting_skill_preserves_existing_files(self):
        installed = self.project / ".claude/skills/project-handoff"
        installed.mkdir(parents=True)
        skill = installed / "SKILL.md"
        skill.write_text("Custom skill")
        with self.assertRaisesRegex(ValueError, "different installed skill"):
            handoff.init(self.project, with_delegate=False)
        self.assertEqual(skill.read_text(), "Custom skill")
        self.assertFalse((self.project / "HANDOFF.md").exists())

    def test_guidance_update_preserves_content_after_block(self):
        path = self.project / "AGENTS.md"
        path.write_bytes(b"before\n" + handoff.START + b"\nold\n" + handoff.END + b"\nafter\n")
        handoff.write(handoff.guidance(path, b"new\n"))
        self.assertEqual(path.read_bytes(), b"before\n" + handoff.START + b"\nnew\n" + handoff.END + b"\nafter\n")


class LauncherTests(unittest.TestCase):
    def test_openai_sessions_disable_auto_in_both_permission_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder) / "litellm"
            runtime.touch(mode=0o700)
            bypass = Path(folder) / "bypass-permissions"
            with (
                patch.multiple(launcher, RUNTIME_LINK=runtime, BYPASS_SETTING=bypass),
                patch.object(launcher, "find_claude", return_value="/fixture/claude"),
                patch.object(launcher, "read_key", return_value="sk-fixture-only"),
                patch.object(launcher, "wait_for_proxy"),
                patch.object(launcher.socket, "socket") as socket,
                patch.object(launcher.subprocess, "Popen") as popen,
            ):
                socket.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 12345)
                popen.return_value.poll.return_value = 0
                popen.return_value.wait.return_value = 0
                for mode in ("acceptEdits", "bypassPermissions"):
                    with self.subTest(mode=mode):
                        if mode == "bypassPermissions":
                            bypass.touch()
                        launcher.launch([])
                        settings = json.loads(popen.call_args.args[0][2])
                        self.assertEqual(settings["permissions"], {
                            "defaultMode": mode, "disableAutoMode": "disable",
                        })

    def test_shell_alias_and_bypass_are_opt_in(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            bin_dir = home / ".local/bin"
            data_dir = home / ".local/share/claude-openai"
            settings = data_dir / "bypass-permissions"
            fake_proxy = home / "litellm"
            fake_proxy.touch(mode=0o700)
            bashrc = home / ".bashrc"
            bashrc.write_text("# Existing setup\n")

            with (
                patch.multiple(launcher, HOME=home, BIN_DIR=bin_dir, DATA_DIR=data_dir,
                               LAUNCHER=bin_dir / "claude-openai", RUNTIME_LINK=data_dir / "litellm",
                               BYPASS_SETTING=settings),
                patch.object(launcher, "install_claude"),
                patch.object(launcher, "read_key", return_value=""),
                redirect_stdout(io.StringIO()),
            ):
                options = ["--no-key", "--litellm-bin", str(fake_proxy)]
                launcher.deploy(options)
                self.assertEqual(bashrc.read_text(), "# Existing setup\n")
                self.assertFalse(settings.exists())
                launcher.deploy(options + ["--default-claude", "--bypass-permissions"])
                self.assertIn(launcher.BASH_LAUNCHER, bashrc.read_bytes())
                self.assertTrue(settings.is_file())
                launcher.deploy(options + ["--no-bypass-permissions"])
                self.assertFalse(settings.exists())


class AutomaticHandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.project = self.base / "workspace"
        self.project.mkdir()
        self.state = self.base / "state"

    def signal(self, tool, event="SessionStart", directory=None, session="fixture"):
        payload = {
            "hook_event_name": event, "session_id": session,
            "cwd": str(directory or self.project),
            "prompt": "PRIVATE PROMPT",
            "transcript_path": "/private/transcript.jsonl",
        }
        return hook.handle(tool, payload, self.state)

    def test_pairs_once_and_notifies_only_after_peer_changes(self):
        handoff_file = self.project / "HANDOFF.md"
        self.assertEqual(self.signal("codex"), "")
        self.assertFalse(handoff_file.exists())
        self.assertIn("Shared HANDOFF.md enabled", self.signal("claude"))
        self.assertTrue(handoff_file.is_file())
        self.assertIn("Shared HANDOFF.md enabled", self.signal("codex", "UserPromptSubmit"))
        self.assertEqual(self.signal("codex", "UserPromptSubmit"), "")
        with handoff_file.open("a") as stream:
            stream.write("\n## 2026-11-28 · Codex · Test\n\nPRIVATE CHECKPOINT BODY\n")
        self.assertEqual(self.signal("codex", "UserPromptSubmit"), "")
        self.assertEqual(
            self.signal("claude", "UserPromptSubmit"),
            "Codex updated HANDOFF.md. Read its latest relevant milestone.",
        )
        self.assertEqual(self.signal("claude", "UserPromptSubmit"), "")
        saved = hook.state_path(self.project, self.state).read_text()
        self.assertNotIn("PRIVATE", saved)
        self.assertNotIn("transcript", saved)

    def test_different_directories_do_not_pair_and_existing_notes_are_preserved(self):
        other = self.base / "other"
        other.mkdir()
        notes = self.project / "HANDOFF.md"
        notes.write_text("Existing handoff\n")
        self.assertEqual(self.signal("codex"), "")
        self.assertEqual(self.signal("claude", directory=other), "")
        self.assertFalse((other / "HANDOFF.md").exists())
        self.assertIn("Shared HANDOFF.md enabled", self.signal("claude"))
        self.assertEqual(notes.read_text(), "Existing handoff\n")

    def test_hook_install_merge_is_repeatable(self):
        settings = self.base / "settings.json"
        settings.write_text('{"theme":"dark","hooks":{"SessionStart":[{"hooks":[{"command":"other"}]}]}}')
        path = self.base / "folder with spaces" / "handoff_hook.py"
        first = handoff.hook_update(settings, path, "claude")
        settings.write_bytes(first.content)
        second = handoff.hook_update(settings, path, "claude")
        result = json.loads(second.content)
        self.assertEqual(first.content, second.content)
        self.assertEqual(result["theme"], "dark")
        self.assertEqual(result["hooks"]["SessionStart"][0]["hooks"][0]["command"], "other")
        self.assertEqual(len(result["hooks"]["SessionStart"]), 2)
        self.assertEqual(len(result["hooks"]["UserPromptSubmit"]), 1)


if __name__ == "__main__":
    unittest.main()
