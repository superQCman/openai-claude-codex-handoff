# OpenAI Claude Code and Codex Handoff

在 Linux 和 macOS 上用 OpenAI API 驱动 Claude Code，让 Claude Code 和 Codex 在同一个工作目录自动配对，通过 `HANDOFF.md` 接续工作。项目包含安装器、自动配对、两边共用的交接技能，以及可选的 Codex 委派技能。

```text
Claude Code ──本机 LiteLLM── OpenAI API
    │
    └── HANDOFF.md ── Codex
```

## 适合谁

已激活 API 额度的合格 ChatGPT Pro 用户，可以使用关联 API 组织的密钥运行此项目。OpenAI 当前公布的 Pro 完整账期 API 额度与对应档位的月费等额。首次额度可能按剩余账期折算，未用额度在周期结束时失效。Codex 登录使用量与 API 账单分别计算，具体余额以关联组织的账单为准。 [OpenAI API 额度权益](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions)

## 安装

需要 Linux 或 macOS、Bash、Python 3.10–3.15（带 `venv`）和 OpenAI API Key。macOS 自带的 `python3` 如果低于 3.10，请先安装受支持的 Python，并用该解释器运行安装器。缺少 Claude Code 时，安装器会用 `curl` 获取官方安装器。LiteLLM 默认安装在用户目录里的独立 Python 环境。 [Claude Code 安装](https://code.claude.com/docs/en/setup) · [LiteLLM 接入 Claude Code](https://docs.litellm.ai/docs/proxy/client_setup/claude_code)

从 GitHub Releases 下载对应平台的 `.tar.gz` 和 `SHA256SUMS`。macOS 安装包适用于 Apple Silicon 和 Intel。在下载目录运行 `shasum -a 256 --ignore-missing -c SHA256SUMS` 校验，Linux 使用 `sha256sum --ignore-missing -c SHA256SUMS`。校验通过后解压并进入解压目录。 [GitHub Releases](https://github.com/superQCman/openai-claude-codex-handoff/releases)

也可以克隆仓库后安装。

```bash
git clone https://github.com/superQCman/openai-claude-codex-handoff.git
cd openai-claude-codex-handoff
```

在解压目录或克隆目录中运行安装器。

```bash
python3 deploy_claude_openai.py
~/.local/bin/claude-openai --check
```

交互式安装时在提示处录入密钥，输入会隐藏。也可以用 `--no-key` 跳过录入，再用 `~/.local/bin/claude-openai --set-key` 添加或轮换，或在运行时提供 `OPENAI_API_KEY`。运行时环境变量优先。安装器将录入的密钥保存在用户私有目录。

默认入口是 `~/.local/bin/claude-openai`。加 `--default-claude` 可让新终端中的 `claude` 指向该入口，支持 Linux 的交互式 Bash，以及 macOS 的交互式 Zsh 和登录式 Bash。已有 LiteLLM 可通过 `--litellm-bin /path/to/litellm` 复用。在隔离环境中明确需要跳过工具审批时，可用 `--bypass-permissions` 将该启动器设为此模式，再用 `--no-bypass-permissions` 关闭。 [Claude Code 权限模式](https://code.claude.com/docs/en/permission-modes)

OpenAI 会话默认使用 `acceptEdits`。启动器禁用了需要 Claude 服务端审查的 Auto mode，避免转接后的工具请求因缺少审查结果被拒绝。 [Claude Code 工具审查](https://code.claude.com/docs/en/permission-modes#server-side-classifier-review)

### bypassPermissions设置

由于无法调用claude模型进行工具审批，只能人工审批部分工具命令。若想完全跳过工具审批，使用下面的命令，复用已有 LiteLLM 和密钥，让 `claude` 以 `bypassPermissions` 开启新会话。

```bash
python3 deploy_claude_openai.py --no-key --default-claude --bypass-permissions \
  --litellm-bin "$HOME/.local/share/claude-openai/litellm"
```

退出旧会话后重新运行 `claude`。如果调用脚本显式传了 `--permission-mode auto`，删除该参数。

### 用 `/resume` 恢复后台会话

更新后，在旧对话所在目录通过本项目的启动器打开 Claude Code，输入 `/resume` 并选择标有 `bg` 的会话。若旧的本机 LiteLLM 端口已经关闭，启动器会尝试在原端口恢复代理。对于只在运行时加载了代理地址的后台会话，安装器加入的 `UserPromptSubmit` 钩子会在下一条消息发出前，使用本机保存的 OpenAI 密钥恢复连接。两种方式都保留原后台进程和对话历史，端口检查不消耗模型额度。 [Claude Code 后台会话恢复](https://code.claude.com/docs/en/sessions#resume-a-running-background-session)

新版启动的代理会随后台会话继续运行，关联的会话全部退出后自动关闭。

## 自动握手与同步

在同一台机器的同一用户下安装一次。

```bash
python3 setup_handoff.py enable-auto
```

重开 Codex，并在 `/hooks` 中审核和信任新增的两条钩子。这是 Codex 对本地钩子的首次授权。重开 Claude Code 后，在同一个项目目录正常开始工作即可。Codex 在首轮任务登记；配对后直接布置任务，平时无需运行技能或同步命令。 [Codex 钩子与授权](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) · [Claude Code 钩子](https://code.claude.com/docs/en/hooks)

两边各出现一次后，该目录完成配对，关闭后重开也可接续。配对时创建或保留 `HANDOFF.md`。每个会话只补充一次简短的写回约定。对方写入新的里程碑后，下一轮只通知读取对应记录，未变化时无提示。钩子在本机运行，无需模型请求，日常交接只消耗实际读取和撰写摘要所需的用量。

```bash
python3 setup_handoff.py status /path/to/project
```

配对以实际工作目录为准，适用于同机本地会话。项目的目标、决定、改动、验证结论和下一步都记录在共享文件里。

[自动协同案例与验收](examples/automatic-collaboration/README.md)演示 Codex 定位一个失败测试、Claude Code 接手修复，再由 Codex 独立验收。案例自带脚本，可检查配对、双方更新和最终测试是否通过。

## 为项目安装规则和技能

希望把交接约定随项目一起分发时，可以安装项目规则和技能。下例中的路径替换为实际工作目录。

```bash
python3 setup_handoff.py init /path/to/project
cd /path/to/project
```

初始化会把交接说明写入或合并到 `AGENTS.md` 和 `CLAUDE.md`，保留已有的 `HANDOFF.md`，并为两边装入同一份项目技能。两边应从同一个工作目录启动。 [Codex 项目技能](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) · [Claude Code 项目技能](https://code.claude.com/docs/en/skills#choose-where-skills-load)

初始化后，新任务照常交代即可。两边会根据项目指令在接手时读取相关记录，在实质改动、验证或阻塞后写回。也可以显式要求交接。

- **Codex** `用 $project-handoff 读取交接，接着完成尚未通过的测试，完成后更新 HANDOFF.md。`
- **Claude Code** `/project-handoff 接着完成尚未通过的测试，完成后更新 HANDOFF.md。`
- **只保存当前进展** `使用 project-handoff 保存本次交接，把下一步留给另一个工具。`

交接文件记录目标、决定、改动、已验证结果和下一步。它服务于同一工作目录里的任务接续。原生聊天记录可以继续在各自工具里使用。

已经有交接文件和项目规则的用户，可以运行 `python3 setup_handoff.py install-skills`，让两边在该机器的各个项目中都能手动调用技能。

## 让 Codex 委派给 Claude Code

在初始化命令后加 `--with-delegate`，或者运行 `python3 setup_handoff.py install-skills --with-delegate`。然后在 Codex 里明确委派。

> 用 `$delegate-to-claude-code` 修复解析器的问题。Claude Code 负责实现，Codex 验收、运行测试并写回 HANDOFF.md。

委派复用已配置的 OpenAI API。Claude Code 在选定目录用文件工具处理代码，Codex 运行需要的命令并核对结果。发给委派会话的是任务所需的交接要点。

## 模型与验证

`/model` 可选择启动器中配置的 OpenAI 模型。新模型可先按它在 OpenAI API 上的实际 ID 测试，再用同一个环境变量启动。

```bash
CLAUDE_OPENAI_MODEL=gpt-5.4-mini ~/.local/bin/claude-openai --check
CLAUDE_OPENAI_MODEL=gpt-5.4-mini ~/.local/bin/claude-openai
```

长期维护菜单时，编辑 `deploy_claude_openai.py` 中的 `OPENAI_MODELS`。要改变默认模型，同时更新 `DEFAULT_MODEL`，再重新运行安装器。模型可用性以 API 项目权限与实际测试结果为准。 [OpenAI 模型目录](https://developers.openai.com/api/docs/models)

在项目根目录运行 `python3 -m unittest discover -s tests -v`，可以检查握手、重复提示、项目隔离、安装选项和交接文件保留。测试使用临时目录和模拟命令。
