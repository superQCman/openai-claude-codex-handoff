#!/usr/bin/env python3

import argparse
import json
from pathlib import Path
import subprocess
import sys


LAUNCHER = Path.home() / ".local/bin/claude-openai"
REPORT_LIMIT = 6000
SYSTEM_NOTE = (
    "Complete the delegated task within the working directory. Preserve unrelated changes. "
    "Keep credentials and unrelated data out of the response. "
    "Finish with a brief report of changes or findings, verification performed, and blockers."
)


def stop(process):
    process.terminate()
    try:
        process.communicate(timeout=12)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()


def describe_failure(output, diagnostics):
    text = (output + diagnostics).lower()
    if "permissionerror" in text and ("socket" in text or "listener.bind" in text):
        return "The execution environment blocked the local Claude Code proxy socket."
    if "set the key first" in text:
        return "Set up the OpenAI key for claude-openai before delegating."
    if "claude code or litellm is missing" in text or "litellm exited before" in text:
        return "The configured Claude Code or LiteLLM launcher could not start."
    if "insufficient_quota" in text or "exceeded your current quota" in text:
        return "The configured OpenAI API reported insufficient quota."
    if "invalid_api_key" in text or "incorrect api key" in text:
        return "The configured OpenAI API rejected its key."
    if "bypasspermissions not supported" in text:
        return "The installed Claude Code launcher did not honor the delegation permission mode."
    return "Claude Code did not return a successful result."


def main():
    parser = argparse.ArgumentParser(description="Run a bounded Claude Code task and print its final report.")
    parser.add_argument("--workdir", type=Path, required=True, help="Directory containing the delegated files.")
    parser.add_argument("--read-only", action="store_true", help="Permit only file reads and searches.")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds to wait for Claude Code.")
    options = parser.parse_args()

    workdir = options.workdir.resolve()
    if not workdir.is_dir():
        parser.error("--workdir must be an existing directory")
    if options.timeout < 1:
        parser.error("--timeout must be positive")
    if sys.stdin.isatty():
        parser.error("provide the task brief on standard input")
    prompt = sys.stdin.read().strip()
    if not prompt:
        parser.error("provide a non-empty task brief on standard input")

    tools = "Read,Glob,Grep" if options.read_only else "Read,Glob,Grep,Edit,Write"
    mode = "dontAsk" if options.read_only else "acceptEdits"
    command = [
        str(LAUNCHER), "-p",
        "--safe-mode", "--restricted", "--strict-mcp-config",
        "--permission-mode", mode, "--permission-prompts", "none",
        "--tools", tools, "--no-session-persistence", "--output-format", "json",
        "--append-system-prompt", SYSTEM_NOTE,
    ]
    try:
        process = subprocess.Popen(
            command, cwd=workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
        )
    except OSError:
        print(f"Could not start the configured launcher at {LAUNCHER}.", file=sys.stderr)
        return 1
    try:
        output, diagnostics = process.communicate(prompt, timeout=options.timeout)
    except subprocess.TimeoutExpired:
        stop(process)
        print("Claude Code timed out. Inspect the working directory for partial edits.", file=sys.stderr)
        return 124
    except KeyboardInterrupt:
        stop(process)
        return 130

    try:
        result = json.loads(output)
    except ValueError:
        result = {}
    if process.returncode or not isinstance(result, dict) or result.get("is_error") or not result.get("result"):
        print(describe_failure(output, diagnostics), file=sys.stderr)
        return 1
    report = str(result["result"]).strip()
    print(report[:REPORT_LIMIT])
    if len(report) > REPORT_LIMIT:
        print("[Report truncated. Inspect the delegated files for details.]")
    denials = result.get("permission_denials") or []
    if denials:
        print(f"Claude Code reported {len(denials)} denied tool calls. Check for incomplete work.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
