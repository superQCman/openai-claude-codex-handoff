from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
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
        self.project = Path(folder.name).resolve()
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
    def test_identifies_legacy_and_current_openai_workers(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(launcher.sys, "platform", "linux"),
        ):
            process = Path(folder) / "123"
            process.mkdir()
            token = "sk-" + "a" * 64
            env = f"ANTHROPIC_BASE_URL=http://127.0.0.1:12345\0ANTHROPIC_AUTH_TOKEN={token}\0ANTHROPIC_MODEL=custom-model\0"
            (process / "environ").write_bytes(env.encode())
            expected = launcher.Gateway(12345, token, "custom-model")
            picker = {"modelPicker": {"replaceBuiltInOptions": True, "options": [
                {"model": "custom-model", "description": "OpenAI API"},
            ]}}
            (process / "cmdline").write_bytes(b"claude\0--settings\0" + json.dumps(picker).encode() + b"\0")
            with patch.object(launcher, "PROC_ROOT", Path(folder)):
                self.assertEqual(launcher.claude_process_gateway(123), expected)

                # The same localhost settings may belong to another provider.
                (process / "cmdline").write_bytes(b"claude\0--settings\0{}\0")
                self.assertIsNone(launcher.claude_process_gateway(123))
                (process / "environ").write_bytes((env + "CLAUDE_OPENAI_GATEWAY=1\0").encode())
                self.assertEqual(launcher.claude_process_gateway(123), expected)

    @unittest.skipUnless(sys.platform == "darwin", "Uses the macOS process API")
    def test_macos_identifies_a_running_openai_worker(self):
        gateway = launcher.Gateway(12345, "sk-" + "a" * 64, "custom-model")
        env = dict(os.environ, ANTHROPIC_BASE_URL=gateway.url,
                   ANTHROPIC_AUTH_TOKEN=gateway.token, ANTHROPIC_MODEL=gateway.model)
        env.pop("CLAUDE_OPENAI_GATEWAY", None)
        picker = {"modelPicker": {"replaceBuiltInOptions": True, "options": [
            {"model": gateway.model, "description": "OpenAI API"},
        ]}}
        command = [sys.executable, "-c", "import time; time.sleep(10)", "", "--settings", json.dumps(picker)]
        with subprocess.Popen(command, env=env) as process:
            try:
                self.assertEqual(launcher.claude_process_gateway(process.pid), gateway)
            finally:
                process.terminate()
        self.assertIsNone(launcher.claude_process_gateway(process.pid))

    def test_recovery_restores_only_closed_ports_in_current_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            dead = launcher.Gateway(12345, "sk-" + "a" * 64, launcher.DEFAULT_MODEL)
            healthy = launcher.Gateway(12346, "sk-" + "b" * 64, launcher.DEFAULT_MODEL)
            with (
                patch.object(launcher, "DATA_DIR", Path(folder)),
                patch.object(launcher, "background_gateways", return_value={dead, healthy}) as sessions,
                patch.object(launcher, "port_is_closed", side_effect=lambda port: port == dead.port),
                patch.object(launcher, "start_gateway") as start,
                patch.object(launcher, "wait_for_proxy") as ready,
            ):
                launcher.recover_background_gateways("/fixture/claude", "sk-test")
                sessions.assert_called_once_with("/fixture/claude", Path.cwd())
                start.assert_called_once_with(dead, "sk-test", "/fixture/claude", "")
                ready.assert_called_once_with(start.return_value, dead.url, dead.token, dead.model)
                start.return_value.stdin.close.assert_called_once_with()

    def test_prompt_hook_recovers_old_background_worker_from_live_environment(self):
        sid = "ab123456-7890-1234-5678-9abcdefabcde"
        gateway = launcher.Gateway(12345, "sk-" + "a" * 64, launcher.DEFAULT_MODEL)
        env = {"ANTHROPIC_BASE_URL": gateway.url, "ANTHROPIC_AUTH_TOKEN": gateway.token, "ANTHROPIC_MODEL": gateway.model}
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "jobs" / sid[:8] / "state.json"
            state.parent.mkdir(parents=True)
            settings = {"modelPicker": {"replaceBuiltInOptions": True, "options": [
                {"model": gateway.model, "description": "OpenAI API"},
            ]}}
            state.write_text(json.dumps({"sessionId": sid, "respawnFlags": ["--settings", json.dumps(settings)]}))
            with (
                patch.dict(launcher.os.environ, dict(env, CLAUDE_CONFIG_DIR=folder), clear=True),
                patch.object(launcher.sys, "stdin", io.StringIO(json.dumps({"session_id": sid}))),
                patch.object(launcher, "port_is_closed", return_value=True),
                patch.object(launcher, "read_key", return_value="sk-test"),
                patch.object(launcher, "find_claude", return_value="/fixture/claude"),
                patch.object(launcher, "recover_gateway") as recover,
            ):
                launcher.recover_current_gateway()
                recover.assert_called_once_with(gateway, "sk-test", "/fixture/claude", sid)

    def test_gateway_stays_up_for_a_prestarted_background_worker(self):
        sid = "ab123456-7890-1234-5678-9abcdefabcde"
        gateway = launcher.Gateway(12345, "sk-" + "a" * 64, launcher.DEFAULT_MODEL)
        with (
            patch.object(launcher, "background_sessions", return_value=[{"sessionId": sid, "pid": 123}]),
            patch.object(launcher, "claude_process_gateway", return_value=None),
            patch.object(launcher, "background_settings", return_value={"env": {
                "CLAUDE_OPENAI_GATEWAY_ID": gateway.fingerprint,
            }}),
        ):
            self.assertTrue(launcher.gateway_has_background_session(gateway, "/fixture/claude", ""))

    def test_openai_sessions_disable_auto_in_both_permission_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder) / "litellm"
            runtime.touch(mode=0o700)
            bypass = Path(folder) / "bypass-permissions"
            with (
                patch.multiple(launcher, RUNTIME_LINK=runtime, BYPASS_SETTING=bypass),
                patch.object(launcher, "find_claude", return_value="/fixture/claude"),
                patch.object(launcher, "read_key", return_value="sk-fixture-only"),
                patch.object(launcher, "recover_background_gateways"),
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
        self.check_installation("linux", ".bashrc", {"SHELL": "/bin/bash"})

    @unittest.skipUnless(sys.platform == "darwin", "Executes the macOS launcher")
    def test_macos_installs_for_zsh_and_uses_selected_python(self):
        self.check_installation("darwin", ".zshrc", {"SHELL": "/bin/zsh", "ZDOTDIR": ""})

    def check_installation(self, platform, config_name, shell_env):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            bin_dir = home / ".local/bin"
            data_dir = home / ".local/share/claude-openai"
            settings = data_dir / "bypass-permissions"
            fake_proxy = home / "litellm"
            fake_proxy.touch(mode=0o700)
            shell_config = home / config_name
            shell_config.write_text("# Existing setup\n")
            executable = bin_dir / "claude-openai"

            with (
                patch.multiple(launcher, HOME=home, BIN_DIR=bin_dir, DATA_DIR=data_dir,
                               LAUNCHER=executable, RUNTIME_LINK=data_dir / "litellm",
                               BYPASS_SETTING=settings),
                patch.object(launcher.sys, "platform", platform),
                patch.object(launcher, "install_claude"),
                patch.dict(launcher.os.environ, dict(shell_env, CLAUDE_CONFIG_DIR=str(home / ".claude"))),
                patch.object(launcher, "read_key", return_value=""),
                redirect_stdout(io.StringIO()),
            ):
                options = ["--no-key", "--litellm-bin", str(fake_proxy)]
                launcher.deploy(options)
                self.assertEqual(shell_config.read_text(), "# Existing setup\n")
                self.assertFalse(settings.exists())
                launcher.deploy(options + ["--default-claude", "--bypass-permissions"])
                self.assertIn(launcher.SHELL_LAUNCHER, shell_config.read_bytes())
                self.assertTrue(settings.is_file())
                launcher.deploy(options + ["--default-claude", "--no-bypass-permissions"])
                self.assertFalse(settings.exists())
                self.assertEqual(shell_config.read_bytes().count(launcher.SHELL_LAUNCHER), 1)
                config = json.loads((home / ".claude/settings.json").read_text())
                self.assertEqual(len(config["hooks"]["UserPromptSubmit"]), 1)
                if platform == "darwin":
                    subprocess.run([str(executable), "--recover-current-gateway"], check=True,
                                   env={"HOME": str(home), "PATH": str(home)})


class AutomaticHandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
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
