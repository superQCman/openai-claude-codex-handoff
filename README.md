# OpenAI Claude Code and Codex Handoff

用 OpenAI API 在 **Linux** 和 **macOS** 上运行 Claude Code。需要和 Codex 接力时，两边通过项目目录里的 `HANDOFF.md` 共享进度、验证结果和下一步。完整聊天记录仍在各自的工具里。

[下载安装包](https://github.com/superQCman/openai-claude-codex-handoff/releases/latest) · [安装](#安装) · [项目交接](#项目交接) · [常用操作](#常用操作)

## 安装

准备一个可用的 OpenAI API 密钥和 **Python 3.10–3.15**（带 `venv`）。用 `python3 --version` 检查版本。macOS 可用 Zsh 或 Bash，Linux 使用 Bash。安装器会安装或复用 Claude Code 和本机转接服务 LiteLLM。 [OpenAI API 密钥](https://platform.openai.com/api-keys) · [macOS Python 下载](https://www.python.org/downloads/macos/)

### 1. 下载并解压

macOS 的 ZIP 安装见下方的 [macOS 便携应用](#macos-便携应用)。在 Linux 上，将 `-linux.tar.gz` 和 `SHA256SUMS` 下载到同一目录，打开终端进入该目录，再运行校验。 [GitHub Releases](https://github.com/superQCman/openai-claude-codex-handoff/releases/latest)

```bash
sha256sum --ignore-missing -c SHA256SUMS
```

看到安装包显示 `OK` 后，解压并进入解压目录。Linux 和 macOS 都可以用 Git 克隆源码，在克隆后的目录运行下一步。

```bash
git clone https://github.com/superQCman/openai-claude-codex-handoff.git
cd openai-claude-codex-handoff
```

### 2. 安装并试用

在安装文件所在目录运行。按提示粘贴密钥并回车，输入会隐藏。`--check` 会发出一次模型请求，成功时会显示类似 `gpt-6.2-sol: OPENAI_OK` 的结果。

```bash
python3 deploy_claude_openai.py
~/.local/bin/claude-openai --check
```

然后进入自己的项目目录，运行 `~/.local/bin/claude-openai`。在 Claude Code 的输入框键入 `/model` 可以切换模型。

若使用 ChatGPT Pro 附带的 API 额度，请先激活权益，再使用关联 API 组织下的项目密钥。Claude Code 的 API 用量与登录 Codex 的用量分别计算。 [OpenAI API 额度权益](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions)

## macOS 便携应用

从 [v0.2.0 Release](https://github.com/superQCman/openai-claude-codex-handoff/releases/tag/v0.2.0) 下载与处理器匹配的 ZIP 和 `SHA256SUMS`。Apple Silicon 选 `arm64`，Intel 选 `x86_64`。在下载目录运行 `shasum -a 256 --ignore-missing -c SHA256SUMS`，看到 ZIP 显示 `OK` 后解压。

`Claude OpenAI.app` 内含 Python 和 LiteLLM，最低目标为 macOS 15。打开应用，在终端里输入项目目录和 OpenAI API 密钥。已有密钥时会复用。应用也会复用兼容的 Claude Code，缺少时会按处理器架构从 Anthropic 官方包获取。首次下载和发送模型请求需要联网。

要从源码构建便携应用，需要 macOS 命令行工具、可移植的 Python 3.12 和同架构的 LiteLLM 社区代理环境。 [Python Build Standalone](https://gregoryszorc.com/docs/python-build-standalone/main/distributions.html)

```zsh
python3.12 -m venv .venv
.venv/bin/python -m pip install 'litellm[proxy]==1.110.3'
python3.12 packaging/macos/build.py \
  --runtime-python /path/to/portable-python/bin/python3 \
  --python-license /path/to/portable-python/LICENSE.txt \
  --proxy-python .venv/bin/python \
  --version 0.2.0 --output dist
```

构建产物位于 `dist`，包括 `.app` 和同架构的 ZIP。当前发布包使用本地签名，尚未提交 Apple 公证。打开方式受 macOS 的 Gatekeeper 设置影响。 [Apple 公证说明](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)

## 项目交接

### 自动交接

安装并登录 Codex CLI，确保两个工具使用**同一台机器、同一用户、同一项目目录**。在安装文件所在目录运行一次，再重开两个工具。 [Codex CLI 安装](https://learn.chatgpt.com/docs/cli)

```bash
python3 setup_handoff.py enable-auto
```

在 Codex 输入 `/hooks`，审核并信任本项目的 `SessionStart` 和 `UserPromptSubmit`。这两个钩子会在启动会话或发送消息时运行。用两个终端进入相同的项目目录，分别启动 `~/.local/bin/claude-openai` 和 `codex`，然后给 Codex 发一条项目任务。 [Codex 钩子审核](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

两边登记后会创建或保留项目里的 `HANDOFF.md`。一边写下新进展后，另一边会在下一轮收到阅读提醒。钩子在本机检查更新，无需调用模型。回到安装文件所在目录运行下方命令，看到 `Paired` 就表示已配对。

```bash
python3 setup_handoff.py status /path/to/project
```

### 手动交接

在安装文件所在目录运行，把 `/path/to/project` 换成实际项目路径。这个命令会安装交接规则和技能，并创建或保留 `HANDOFF.md`。

```bash
python3 setup_handoff.py init /path/to/project
```

在两个工具里打开同一个项目。对当前工具说「把改动、验证结果和下一步写到 `HANDOFF.md`」，再对另一边说「读 `HANDOFF.md`，接着做下一步」。macOS 的 `v0.2.0` 已验证 API 连通和桌面应用手动交接，桌面端自动提醒仍待验收。 [v0.2.0 发布说明](https://github.com/superQCman/openai-claude-codex-handoff/releases/tag/v0.2.0)

## 常用操作

| 想做什么 | 操作 |
| --- | --- |
| 更换密钥 | 运行 `~/.local/bin/claude-openai --set-key`，再运行 `~/.local/bin/claude-openai --check`。终端里的 `OPENAI_API_KEY` 优先于本机保存的密钥。 |
| 试用菜单外的模型 | 在终端运行 `CLAUDE_OPENAI_MODEL=gpt-5.4-mini ~/.local/bin/claude-openai --check`，把示例换成实际模型 ID。验证通过后，去掉 `--check` 即可启动。 |
| 直接输入 `claude` 启动 | 重跑安装器并加 `--default-claude`，再打开新终端。支持 Linux Bash、macOS Zsh 和 macOS 登录式 Bash。 |
| 升级 | 下载并解压新版安装包，或在克隆目录执行 `git pull --ff-only`。在新版本目录运行 `python3 deploy_claude_openai.py --no-key`。此前用了 `--litellm-bin` 时继续传入原路径。 |
| 恢复旧后台对话 | 用 `~/.local/bin/claude-openai` 在原目录启动，再用 `/resume` 选回旧对话。对于本项目的后台会话，启动器会尝试恢复失效的本机代理。部分会话在下一条消息发出前恢复，需要本机保存的 API 密钥。 |

长期调整默认模型或模型菜单时，修改 `deploy_claude_openai.py` 中的 `DEFAULT_MODEL` 或 `OPENAI_MODELS`，再重跑安装器。

如果 `--check` 失败，先检查网络、密钥、API 额度和模型权限。安装 Claude Code 失败时，可按官方说明先安装 Claude Code，再重跑本项目的安装器。 [Claude Code 安装说明](https://code.claude.com/docs/en/setup)

### 开启或撤销跳过工具审批

在包含 `deploy_claude_openai.py` 的安装包解压目录或仓库目录运行下面的命令。`--no-key` 会跳过密钥录入。此前用了 `--litellm-bin` 时，继续传入原路径。

**开启**。在可信的隔离环境中，将新会话的默认模式设为 `bypassPermissions`，跳过常规工具审批。

```bash
python3 deploy_claude_openai.py --no-key --bypass-permissions
```

**撤销**。将启动器的默认模式恢复为 `acceptEdits`，自动放行常规文件编辑。

```bash
python3 deploy_claude_openai.py --no-key --no-bypass-permissions
```

执行对应命令后，退出当前 Claude Code 会话，再从项目目录运行 `~/.local/bin/claude-openai`。已配置 `--default-claude` 时，也可以直接运行 `claude`。如果启动命令里还带着 `--permission-mode auto`，请去掉它。OpenAI 转接会话已停用依赖 Claude 服务端审查的 Auto mode。 [Claude Code 权限模式](https://code.claude.com/docs/en/permission-modes)

### 委派给 Claude Code

需要手动交接技能在各项目中都能用时，运行 `python3 setup_handoff.py install-skills`。想让 Codex 把实现交给 Claude Code，可给 `init` 或 `install-skills` 加 `--with-delegate`，再对 Codex 说「用 `$delegate-to-claude-code` 修复失败的测试，完成后由你运行测试并更新 `HANDOFF.md`」。

## 项目自检

在安装文件所在目录运行 `python3 -m unittest discover -s tests -v`。要体验完整接力，可以跟着仓库中的矩形面积案例操作并运行验收脚本。 [协同案例](examples/automatic-collaboration/README.md)
