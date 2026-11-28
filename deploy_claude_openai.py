#!/usr/bin/env python3
# claude-openai deployment script

import argparse
import errno
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
import venv


HOME = Path.home()
BIN_DIR = HOME / ".local/bin"
LAUNCHER = BIN_DIR / "claude-openai"
DATA_DIR = HOME / ".local/share/claude-openai"
APP_RESOURCES = Path(__file__).resolve().parent
BUNDLED = (
    sys.platform == "darwin"
    and APP_RESOURCES.name == "Resources"
    and APP_RESOURCES.parent.name == "Contents"
    and APP_RESOURCES.parent.parent.suffix == ".app"
)
APP_CLAUDE = DATA_DIR / "macos-app/claude"
KEY_FILE = HOME / ".config/claude-openai/api-key"
OPENAI_BASE = "https://api.openai.com/v1"
LITELLM_VERSION = "1.110.3"
VENV_DIR = DATA_DIR / ("venv-" + LITELLM_VERSION)
VENV_LITELLM = VENV_DIR / "bin/litellm"
RUNTIME_LINK = APP_RESOURCES / "litellm" if BUNDLED else DATA_DIR / "litellm"
BYPASS_SETTING = DATA_DIR / "bypass-permissions"
PROC_ROOT = Path("/proc")
DEFAULT_MODEL = "gpt-6.2-sol"
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
LOCAL_GATEWAY = re.compile(rb"http://127\.0\.0\.1:([0-9]{1,5})")
LOCAL_TOKEN = re.compile(rb"sk-[0-9a-f]{64}")
SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
OPENAI_MODELS = (
    DEFAULT_MODEL,
    "gpt-6.2-astra",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-5.6-sol",
    "gpt-5.5",
    "gpt-5.4",
    "gpt-5.4-mini",
)
SHELL_LAUNCHER = b'''# Start Claude Code with the OpenAI model picker.
claude() {
    "$HOME/.local/bin/claude-openai" "$@"
}
'''


class Gateway(NamedTuple):
    port: int
    token: str
    model: str

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    @property
    def fingerprint(self):
        return hashlib.sha256(self.token.encode()).hexdigest()


def find_claude():
    if BUNDLED and os.access(APP_CLAUDE, os.X_OK):
        return str(APP_CLAUDE)
    path = BIN_DIR / "claude"
    return str(path) if os.access(path, os.X_OK) else shutil.which("claude")


def install_claude(env):
    if not find_claude():
        if not shutil.which("curl"):
            raise SystemExit("Install curl, or install Claude Code before running this script.")
        print("Installing Claude Code with the official installer...", flush=True)
        with tempfile.TemporaryDirectory(prefix="claude-code-install-") as temp:
            installer = Path(temp) / "install.sh"
            subprocess.run(
                ["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "2",
                 "--proto", "=https", "--proto-redir", "=https", "--output", str(installer),
                 "https://claude.ai/install.sh"],
                check=True, env=env,
            )
            subprocess.run(["bash", str(installer)], check=True, env=env)
    claude = find_claude()
    if not claude:
        raise SystemExit("The Claude Code executable could not be found after installation.")
    reported = subprocess.check_output([claude, "--version"], text=True, env=env)
    version = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", reported)
    if not version or tuple(map(int, version.groups())) < (2, 1, 242):
        raise SystemExit("The model picker requires Claude Code 2.1.242 or later. Run claude update.")


def install_litellm(existing, env):
    if existing:
        target = existing.resolve()
        if not target.is_file() or not os.access(target, os.X_OK):
            raise SystemExit("The supplied LiteLLM executable does not exist or cannot run.")
        return target
    python = VENV_DIR / "bin/python"
    if not python.exists() or not (VENV_DIR / "bin/pip").exists():
        try:
            venv.EnvBuilder(with_pip=True).create(VENV_DIR)
        except (OSError, subprocess.CalledProcessError):
            if sys.platform == "darwin":
                raise SystemExit("Could not create a Python environment. Install Python with venv support and retry.")
            raise SystemExit("Could not create a Python environment. Install python3-venv and retry.")
    installed = subprocess.run(
        [str(python), "-c",
         "from importlib.metadata import version; import sys; "
         "sys.exit(0 if version('litellm') == sys.argv[1] else 1)", LITELLM_VERSION],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if installed.returncode or not os.access(VENV_LITELLM, os.X_OK):
        print(f"Installing LiteLLM {LITELLM_VERSION} in a private Python environment...", flush=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
             f"litellm[proxy]=={LITELLM_VERSION}"],
            check=True, env=env,
        )
    return VENV_LITELLM


def configure_shell_launcher():
    shell = "Bash"
    rc = HOME / ".bashrc"
    if sys.platform == "darwin":
        if Path(os.environ.get("SHELL", "")).name == "bash":
            profiles = [HOME / name for name in (".bash_profile", ".bash_login", ".profile")]
            rc = next((path for path in profiles if path.is_file()), profiles[0])
        else:
            shell = "Zsh"
            rc = Path(os.environ.get("ZDOTDIR") or HOME) / ".zshrc"
    rc = rc.resolve()
    try:
        original = rc.read_bytes()
        mode = stat.S_IMODE(rc.stat().st_mode)
    except FileNotFoundError:
        original = b""
        mode = 0o600
    if SHELL_LAUNCHER in original:
        return rc
    if re.search(rb"(?m)^\s*(?:alias\s+claude=|(?:function\s+)?claude\s*\(|function\s+claude\s*\{)", original):
        print(f"An existing {shell} definition for claude takes precedence. Start the OpenAI session with {LAUNCHER}.")
        return None

    separator = b"\n" if original.endswith(b"\n") else b"\n\n"
    rc.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=rc.parent, prefix=f"{rc.name}-claude-", delete=False) as file:
        pending = Path(file.name)
        try:
            file.write((original + separator if original else b"") + SHELL_LAUNCHER)
            file.flush()
            current = rc.read_bytes() if rc.exists() else b""
            if current != original:
                raise SystemExit(f"{rc} changed during installation. Rerun the installer.")
            pending.chmod(mode)
            pending.replace(rc)
        finally:
            pending.unlink(missing_ok=True)
    return rc


def claude_config_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")


def configure_recovery_hook():
    path = (claude_config_dir() / "settings.json").resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        original = path.read_bytes()
    except FileNotFoundError:
        original = b""
    try:
        settings = json.loads(original) if original else {}
        entries = settings.setdefault("hooks", {}).setdefault("UserPromptSubmit", [])
        command = shlex.join([str(LAUNCHER), "--recover-current-gateway"])
        if any(hook.get("command") == command for entry in entries for hook in entry.get("hooks", [])):
            return
        entries.append({"hooks": [{"type": "command", "command": command, "timeout": 35}]})
    except (ValueError, TypeError, AttributeError):
        print(f"Could not add the gateway recovery hook to {path}.", file=sys.stderr)
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        try:
            file.write(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
            file.flush()
            if (path.read_bytes() if path.exists() else b"") != original:
                raise SystemExit("Claude Code settings changed during installation. Rerun the installer.")
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def deploy(args):
    parser = argparse.ArgumentParser(description="Install Claude Code with a local OpenAI gateway on Linux or macOS.")
    parser.add_argument("--no-key", action="store_true", help="Skip interactive OpenAI key setup.")
    parser.add_argument("--litellm-bin", type=Path, help="Use an already installed LiteLLM Proxy executable.")
    parser.add_argument("--replace-launcher", action="store_true", help="Replace an older launcher installed separately.")
    parser.add_argument("--default-claude", action="store_true",
                        help="Make claude open this launcher in Bash on Linux or Zsh/Bash on macOS.")
    parser.add_argument("--bypass-permissions", action=argparse.BooleanOptionalAction, default=None,
                        help="Set whether this launcher defaults to bypassPermissions.")
    options = parser.parse_args(args)
    if sys.platform not in ("linux", "darwin") or not (3, 10) <= sys.version_info[:2] < (3, 16):
        raise SystemExit("This installer requires Linux or macOS and Python 3.10 through 3.15.")
    env = os.environ.copy()
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "LITELLM_MASTER_KEY"):
        env.pop(name, None)
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (DATA_DIR / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if LAUNCHER.exists() and not options.replace_launcher:
            with LAUNCHER.open("rb") as current:
                if b"# claude-openai deployment script\n" not in current.read(120):
                    raise SystemExit("An existing claude-openai belongs to another installation. Use --replace-launcher to replace it.")
        install_claude(env)
        target = install_litellm(options.litellm_bin, env)
        with tempfile.TemporaryDirectory(dir=DATA_DIR) as staging:
            link = Path(staging) / "litellm"
            link.symlink_to(target)
            link.replace(RUNTIME_LINK)
        BIN_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BIN_DIR) as staging:
            executable = Path(staging) / LAUNCHER.name
            if sys.platform == "darwin":
                # Hooks may have a different PATH and macOS ships an older Python.
                # This header is valid in both sh and Python, even if the path has spaces.
                _, marker, source = Path(__file__).read_bytes().split(b"\n", 2)
                command = f'exec {shlex.quote(sys.executable)} "$0" "$@"'
                header = b"\n".join((b"#!/bin/sh", marker, b'""":"', os.fsencode(command), b'":"""', b""))
                executable.write_bytes(header + source)
            else:
                shutil.copyfile(__file__, executable)
            executable.chmod(0o700)
            executable.replace(LAUNCHER)
        configure_recovery_hook()
        if options.bypass_permissions is True:
            BYPASS_SETTING.touch(mode=0o600, exist_ok=True)
        elif options.bypass_permissions is False:
            BYPASS_SETTING.unlink(missing_ok=True)
        shell_config = configure_shell_launcher() if options.default_claude else None
    print("Installed " + str(LAUNCHER), flush=True)
    has_key = bool(read_key())
    if not options.no_key and not has_key and sys.stdin.isatty():
        save_key()
        has_key = True
    command = "claude-openai" if shutil.which("claude-openai") == str(LAUNCHER) else shlex.quote(str(LAUNCHER))
    if not has_key:
        print(f"Set your OpenAI API key with {command} --set-key")
    print(f"Verify the connection with {command} --check")
    if shell_config:
        print(f"Open a new terminal or run source {shlex.quote(str(shell_config))}, then run claude.")


def read_key():
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    try:
        return KEY_FILE.read_text().strip()
    except FileNotFoundError:
        return ""


def save_key():
    if not sys.stdin.isatty():
        raise SystemExit("Run claude-openai --set-key in an interactive terminal.")
    key = getpass.getpass("OpenAI API key (input hidden): ").strip()
    if not key.startswith("sk-") or any(char.isspace() for char in key):
        raise SystemExit("Enter the OpenAI API key beginning with sk-.")
    KEY_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    KEY_FILE.parent.chmod(0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=KEY_FILE.parent, delete=False) as file:
        temp_path = Path(file.name)
        try:
            file.write(key + "\n")
            file.flush()
            temp_path.replace(KEY_FILE)
        finally:
            temp_path.unlink(missing_ok=True)
    print("OpenAI key saved in " + str(KEY_FILE))


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def wait_for_proxy(process, base_url, token, model):
    opener = build_opener(ProxyHandler({}))
    request = Request(base_url + "/v1/models", headers={"Authorization": "Bearer " + token})
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("LiteLLM exited before Claude Code could connect.")
        try:
            with opener.open(request, timeout=1) as response:
                if any(item.get("id") == model for item in json.load(response).get("data", [])):
                    return
        except (OSError, URLError, ValueError):
            pass
        time.sleep(0.2)
    raise RuntimeError("The local LiteLLM connection did not become ready.")


def background_sessions(claude):
    env = {name: value for name, value in os.environ.items() if name not in ("OPENAI_API_KEY", "LITELLM_MASTER_KEY")}
    try:
        result = subprocess.check_output([claude, "agents", "--json"], env=env, stderr=subprocess.DEVNULL, timeout=4)
        sessions = json.loads(result)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if not isinstance(sessions, list):
        return []
    return [row for row in sessions if isinstance(row, dict) and row.get("kind") == "background"]


def background_gateways(claude, cwd=None):
    gateways = set()
    for session in background_sessions(claude):
        pid = session.get("pid")
        if type(pid) is not int or pid <= 0:
            continue
        if cwd is not None:
            session_dir = session.get("cwd")
            if not isinstance(session_dir, str) or os.path.realpath(session_dir) != str(cwd):
                continue
        gateway = claude_process_gateway(pid)
        if gateway:
            gateways.add(gateway)
    return gateways


def launch_settings(args):
    try:
        return json.loads(args[args.index("--settings") + 1])
    except (ValueError, IndexError, TypeError, AttributeError):
        return {}


def is_openai_picker(settings, model):
    try:
        picker = settings["modelPicker"]
        return picker["replaceBuiltInOptions"] and any(
            option.get("model") == model and option.get("description") == "OpenAI API"
            for option in picker["options"]
        )
    except (KeyError, TypeError, AttributeError):
        return False


def background_settings(session_id, job_id=None):
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return {}
    job_id = job_id or session_id[:8]
    if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{8}", job_id):
        return {}
    try:
        state = json.loads((claude_config_dir() / "jobs" / job_id / "state.json").read_bytes())
        if session_id in (state.get("sessionId"), state.get("resumeSessionId")):
            return launch_settings(state.get("respawnFlags", []))
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def gateway_from_env(env):
    url = LOCAL_GATEWAY.fullmatch(env.get(b"ANTHROPIC_BASE_URL", b""))
    token = LOCAL_TOKEN.fullmatch(env.get(b"ANTHROPIC_AUTH_TOKEN", b""))
    model = os.fsdecode(env.get(b"ANTHROPIC_MODEL", b""))
    if url and token and MODEL_ID.fullmatch(model) and 0 < int(url[1]) <= 65535:
        return Gateway(int(url[1]), token[0].decode("ascii"), model)
    return None


def macos_process_arguments(pid):
    import ctypes

    # See <sys/sysctl.h> for CTL_KERN and KERN_PROCARGS2. The kernel checks
    # process ownership and can omit the environment of protected processes.
    sysctl = ctypes.CDLL(None).sysctl
    sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                       ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
    size = ctypes.c_size_t(os.sysconf("SC_ARG_MAX") + struct.calcsize("i"))
    buffer = ctypes.create_string_buffer(size.value)
    query = (ctypes.c_int * 3)(1, 49, pid)
    if sysctl(query, len(query), buffer, ctypes.byref(size), None, 0) != 0:
        return [], []

    # The buffer starts with argc, the executable path and NUL padding,
    # followed by argc NUL-separated arguments and then the environment.
    if size.value <= struct.calcsize("i"):
        return [], []
    count, = struct.unpack_from("i", buffer)
    _, _, strings = buffer[struct.calcsize("i"):size.value].partition(b"\0")
    if count <= 0:
        return [], []
    parts = strings.lstrip(b"\0").split(b"\0", count)
    if len(parts) != count + 1:
        return [], []
    return parts[:-1], parts[-1].split(b"\0")


def claude_process_gateway(pid):
    # Only reuse credentials from a running worker launched with our OpenAI picker.
    macos = sys.platform == "darwin"
    try:
        if macos:
            args, entries = macos_process_arguments(pid)
        else:
            process = PROC_ROOT / str(pid)
            if process.stat().st_uid != os.getuid():
                return None
            entries = (process / "environ").read_bytes().split(b"\0")
        env = dict(item.split(b"=", 1) for item in entries if b"=" in item)
        gateway = gateway_from_env(env)
        if not gateway or env.get(b"CLAUDE_OPENAI_GATEWAY") == b"1":
            return gateway
        if not macos:
            args = (process / "cmdline").read_bytes().split(b"\0")
        if is_openai_picker(launch_settings([os.fsdecode(arg) for arg in args]), gateway.model):
            return gateway
    except OSError:
        pass
    return None


def port_is_closed(port):
    with socket.socket() as connection:
        connection.settimeout(0.3)
        return connection.connect_ex(("127.0.0.1", port)) == errno.ECONNREFUSED


def start_gateway(gateway, key, claude, session_id=""):
    env = os.environ.copy()
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_BASE_URL", "OPENAI_API_BASE", "DATABASE_URL"):
        env.pop(name, None)
    env.update(OPENAI_API_KEY=key, LITELLM_MASTER_KEY=gateway.token, LITELLM_LOCAL_MODEL_COST_MAP="True")
    python_flags = ["-I", "-B"] if BUNDLED else []
    return subprocess.Popen(
        [sys.executable, *python_flags, str(Path(__file__).resolve()), "--gateway-worker", str(gateway.port), gateway.model,
         claude, session_id],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def recover_background_gateways(claude, key):
    missing = [gateway for gateway in background_gateways(claude, Path.cwd()) if port_is_closed(gateway.port)]
    if not missing:
        return
    for gateway in missing:
        recover_gateway(gateway, key, claude)


def recover_gateway(gateway, key, claude, session_id=""):
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (DATA_DIR / "gateway-recovery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not port_is_closed(gateway.port):
            return
        worker = start_gateway(gateway, key, claude, session_id)
        try:
            wait_for_proxy(worker, gateway.url, gateway.token, gateway.model)
        except RuntimeError:
            stop_process(worker)
            print(f"Could not restore the OpenAI gateway on local port {gateway.port}.", file=sys.stderr)
        finally:
            worker.stdin.close()


def recover_current_gateway():
    gateway = gateway_from_env(os.environb)
    if not gateway or not port_is_closed(gateway.port):
        return
    try:
        session_id = json.load(sys.stdin).get("session_id", "")
    except (ValueError, AttributeError):
        return
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return
    if os.environ.get("CLAUDE_OPENAI_GATEWAY") != "1" and not is_openai_picker(
        background_settings(session_id), gateway.model
    ):
        return
    key, claude = read_key(), find_claude()
    if key and claude:
        recover_gateway(gateway, key, claude, session_id)


def gateway_has_background_session(gateway, claude, attached_id):
    for session in background_sessions(claude):
        session_id = session.get("sessionId")
        if attached_id and attached_id == session_id:
            return True
        pid = session.get("pid")
        if type(pid) is int and pid > 0 and claude_process_gateway(pid) == gateway:
            return True
        settings = background_settings(session_id, session.get("id"))
        if isinstance(settings, dict) and isinstance(settings.get("env"), dict):
            if settings["env"].get("CLAUDE_OPENAI_GATEWAY_ID") == gateway.fingerprint:
                return True
    return False


def serve_gateway(gateway, claude, session_id):
    models = list(dict.fromkeys((gateway.model, *OPENAI_MODELS)))
    config = {
        "model_list": [
            {
                "model_name": model,
                "litellm_params": {
                    "model": "openai/" + model,
                    "api_base": OPENAI_BASE,
                    "api_key": "os.environ/OPENAI_API_KEY",
                },
            }
            for model in models
        ],
        "litellm_settings": {"drop_params": True},
        "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"},
    }
    with tempfile.TemporaryDirectory(prefix="claude-openai-gateway-") as temp:
        config_path = Path(temp) / "config.yaml"
        config_path.write_text(json.dumps(config))
        command = [str(RUNTIME_LINK.resolve()), "--config", str(config_path), "--host", "127.0.0.1",
                   "--port", str(gateway.port)]
        # The launcher holds this pipe open until foreground Claude Code exits. The
        # detached worker then keeps serving any Claude background job using this URL.
        foreground = True
        proxy = subprocess.Popen(command, cwd=temp)
        try:
            wait_for_proxy(proxy, gateway.url, gateway.token, gateway.model)
            next_check = 0
            while True:
                if foreground and select.select([sys.stdin], [], [], 1)[0]:
                    foreground = False
                    next_check = time.monotonic() + 3
                elif not foreground:
                    time.sleep(1)
                if not foreground and time.monotonic() >= next_check:
                    if not gateway_has_background_session(gateway, claude, session_id):
                        return 0
                    next_check = time.monotonic() + 10
                if proxy.poll() is not None:
                    proxy = subprocess.Popen(command, cwd=temp)
                    wait_for_proxy(proxy, gateway.url, gateway.token, gateway.model)
        finally:
            stop_process(proxy)


def launch(args, check=False):
    key = read_key()
    if not key:
        raise SystemExit("Set the key first with claude-openai --set-key, or export OPENAI_API_KEY.")

    model = os.environ.get("CLAUDE_OPENAI_MODEL", DEFAULT_MODEL)
    if not MODEL_ID.fullmatch(model):
        raise SystemExit("CLAUDE_OPENAI_MODEL must be an OpenAI model ID.")
    models = list(dict.fromkeys((model, *OPENAI_MODELS)))
    claude_path = find_claude()
    if not claude_path or not os.access(RUNTIME_LINK, os.X_OK):
        raise SystemExit("Claude Code or LiteLLM is missing. Run deploy_claude_openai.py again.")

    if not check:
        recover_background_gateways(claude_path, key)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        gateway = Gateway(listener.getsockname()[1], "sk-" + secrets.token_hex(32), model)
    claude_env = os.environ.copy()
    for name in (
        "OPENAI_API_KEY", "LITELLM_MASTER_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_CUSTOM_HEADERS",
        "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
    ):
        claude_env.pop(name, None)
    no_proxy = ",".join(filter(None, [claude_env.get("NO_PROXY"), claude_env.get("no_proxy"), "127.0.0.1", "localhost"]))
    claude_env.update(
        CLAUDE_OPENAI_GATEWAY="1",
        ANTHROPIC_BASE_URL=gateway.url,
        ANTHROPIC_AUTH_TOKEN=gateway.token,
        ANTHROPIC_MODEL=model,
        ANTHROPIC_DEFAULT_SONNET_MODEL=model,
        ANTHROPIC_DEFAULT_OPUS_MODEL=model,
        ANTHROPIC_DEFAULT_HAIKU_MODEL=model,
        CLAUDE_CODE_SUBAGENT_MODEL=model,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        NO_PROXY=no_proxy,
        no_proxy=no_proxy,
    )
    with tempfile.TemporaryDirectory(prefix="claude-openai-") as temp:
        settings = {
            "env": {"CLAUDE_OPENAI_GATEWAY_ID": gateway.fingerprint},
            "permissions": {"defaultMode": "acceptEdits", "disableAutoMode": "disable"},
            "modelPicker": {
                "replaceBuiltInOptions": True,
                "options": [
                    {"model": model_id, "label": model_id, "description": "OpenAI API"}
                    for model_id in models
                ],
            },
        }
        if BYPASS_SETTING.is_file():
            settings["permissions"]["defaultMode"] = "bypassPermissions"
            settings["skipDangerousModePermissionPrompt"] = True
        command = [claude_path, "--settings", json.dumps(settings)]
        if check:
            claude_env["CLAUDE_CONFIG_DIR"] = str(Path(temp) / "claude")
            command.extend(["-p", "--strict-mcp-config", "--tools", "", "--no-session-persistence",
                            "--output-format", "json", "--", "Reply with exactly OPENAI_OK."])
        else:
            command.extend(args)
        worker = start_gateway(gateway, key, claude_path)
        try:
            wait_for_proxy(worker, gateway.url, gateway.token, model)
            claude = subprocess.Popen(
                command, env=claude_env, cwd=temp if check else None,
                stdout=subprocess.PIPE if check else None, text=check,
            )
            previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                if not check:
                    return claude.wait()
                output, _ = claude.communicate(timeout=60)
                try:
                    result = json.loads(output)
                except ValueError:
                    result = {}
                if (claude.returncode == 0 and not result.get("is_error")
                        and str(result.get("result", "")).strip() == "OPENAI_OK"
                        and model in (result.get("modelUsage") or {})):
                    print(f"{model}: OPENAI_OK")
                    return 0
                raise SystemExit(f"{model}: OpenAI check failed. Verify that the key can use this model.")
            except subprocess.TimeoutExpired:
                raise SystemExit(f"{model}: OpenAI check timed out.")
            finally:
                signal.signal(signal.SIGINT, previous)
                stop_process(claude)
        finally:
            worker.stdin.close()
            if check:
                stop_process(worker)


def on_exit_signal(signum, _frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    args = sys.argv[1:]
    if Path(sys.argv[0]).name != LAUNCHER.name:
        deploy(args)
    elif args == ["--set-key"]:
        save_key()
    else:
        signal.signal(signal.SIGTERM, on_exit_signal)
        signal.signal(signal.SIGHUP, on_exit_signal)
        if args[:1] == ["--gateway-worker"]:
            port, model, claude, session_id = args[1:]
            gateway = Gateway(int(port), os.environ["LITELLM_MASTER_KEY"], model)
            raise SystemExit(serve_gateway(gateway, claude, session_id))
        if args == ["--recover-current-gateway"]:
            raise SystemExit(recover_current_gateway())
        try:
            raise SystemExit(launch(args, check=args == ["--check"]))
        except RuntimeError as error:
            raise SystemExit(str(error)) from None
