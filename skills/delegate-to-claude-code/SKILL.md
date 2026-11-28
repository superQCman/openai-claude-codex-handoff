---
name: delegate-to-claude-code
description: Delegate bounded coding and repository analysis to the configured Claude Code CLI, then verify its work in Codex. Use when the user asks to delegate work to Claude Code or to conserve Codex usage with this workflow.
---

# Delegate to Claude Code

Use the existing `~/.local/bin/claude-openai` launcher. Claude Code reads and edits the selected working directory through the user's configured OpenAI API. Codex owns the task scope, command execution, and final verification.

1. Read the applicable repository instructions and check for existing edits. Choose one coherent piece of work whose implementation takes more effort than reviewing it. Use an appropriately scoped working directory and keep concurrent edits out of the same files.
2. Write a short task brief with the goal, allowed files or directories, relevant repository rules, and acceptance criteria. Point to files the delegate can read. Keep credentials and unrelated data out of the brief and task scope.
3. Run the helper with that brief on standard input. Use `--read-only` for analysis and review. The helper limits Claude Code to file tools and overrides the interactive launcher's permission mode for this run.

   ```bash
   python3 <skill-directory>/scripts/run_claude.py --workdir <absolute-task-directory> <<'TASK'
   Implement the requested behavior in the named files. Follow the repository rules below and preserve existing edits.
   TASK
   ```

4. Inspect the resulting diff or requested evidence and run the smallest relevant checks yourself. Treat Claude Code's report as a claim to verify. Send a focused follow-up only if it saves work. If a run fails or times out, inspect partial edits before retrying or completing the task directly.

Use ordinary execution permissions where they allow the local proxy. If loopback is blocked or already known to be blocked, use a permitted network-enabled invocation of the same restricted helper for the selected directory and request approval when the environment requires it. Run with the user's configured proxy environment if the launcher depends on it. Keep command execution, Git changes, dependency installation, and publishing in Codex under the original task authorization.
