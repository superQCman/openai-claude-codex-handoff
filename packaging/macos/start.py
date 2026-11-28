import base64
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen

import certifi


RESOURCES = Path(__file__).resolve().parent
LAUNCHER = RESOURCES / "claude-openai"
NPM = "https://registry.npmjs.org"
SIGNER = 'anchor apple generic and certificate leaf[subject.OU] = "Q6L2SF6YDW" and identifier "com.anthropic.claude-code"'


def download_claude(target):
    architecture = {"arm64": "arm64", "x86_64": "x64"}.get(platform.machine())
    if not architecture:
        raise ValueError("这个安装包不支持当前 Mac 的处理器。")
    package = f"claude-code-darwin-{architecture}"
    context = ssl.create_default_context(cafile=certifi.where())
    print("正在从 Anthropic 官方 npm 包获取 Claude Code…", flush=True)
    with urlopen(f"{NPM}/@anthropic-ai%2F{package}/latest", context=context, timeout=30) as response:
        metadata = json.load(response)
    version = metadata["version"]
    if metadata["name"] != f"@anthropic-ai/{package}" or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Claude Code 官方包的名称或版本无效。")
    url = f"{NPM}/@anthropic-ai/{package}/-/{package}-{version}.tgz"
    if metadata["dist"]["tarball"] != url:
        raise ValueError("Claude Code 官方包地址与预期不符。")

    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        archive = Path(staging) / "claude.tgz"
        with urlopen(url, context=context, timeout=30) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha512").digest()
        if metadata["dist"]["integrity"] != "sha512-" + base64.b64encode(digest).decode():
            raise ValueError("Claude Code 安装包校验失败。")
        candidate = Path(staging) / target.name
        with tarfile.open(archive) as bundle:
            item = bundle.getmember("package/claude")
            if not item.isfile():
                raise ValueError("Claude Code 安装包缺少可执行文件。")
            with bundle.extractfile(item) as binary, candidate.open("wb") as output:
                shutil.copyfileobj(binary, output)
        candidate.chmod(0o700)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "-R", "=" + SIGNER, str(candidate)], check=True)
        candidate.replace(target)


def main(args):
    if args == ["--self-test"]:
        print(f"Python {platform.python_version()} · LiteLLM {importlib.metadata.version('litellm')}")
        return subprocess.run([str(RESOURCES / "litellm"), "--version"], check=False).returncode
    if args[:1] == ["--handoff"]:
        os.execv(sys.executable, [sys.executable, "-E", "-s", "-B", str(RESOURCES / "setup_handoff.py"), *args[1:]])

    launcher = runpy.run_path(str(LAUNCHER), run_name="bundled_claude_openai")
    mode = args[:1]
    if mode != ["--set-key"]:
        env = os.environ.copy()
        for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "LITELLM_MASTER_KEY"):
            env.pop(name, None)
        if launcher["find_claude"]():
            try:
                launcher["install_claude"](env)
            except (SystemExit, subprocess.SubprocessError):
                download_claude(launcher["APP_CLAUDE"])
        else:
            download_claude(launcher["APP_CLAUDE"])
        if not launcher["read_key"]():
            launcher["save_key"]()

    if not args:
        default = Path.home() / "Documents"
        entered = input(f"项目目录（按回车使用 {default}）\n> ").strip()
        project = Path(entered).expanduser() if entered else default
        os.chdir(project)
    os.execv(sys.executable, [sys.executable, "-I", "-B", str(LAUNCHER), *args])


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        raise SystemExit(f"Claude OpenAI 启动失败。{error}") from None
