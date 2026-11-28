import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile


SCRIPTS = Path(__file__).resolve().parent
SOURCE = SCRIPTS.parents[1]
PRODUCT = "Claude OpenAI"
MINIMUM_MACOS = "15.0"
UNBUNDLED_PACKAGES = (
    "litellm_enterprise", "litellm_enterprise-*.dist-info",
    "psycopg", "psycopg-*.dist-info", "psycopg_binary", "psycopg_binary.libs", "psycopg_binary-*.dist-info",
)


def describe(python):
    script = """
import importlib.metadata, json, platform, sys, sysconfig
try:
    litellm = importlib.metadata.version('litellm')
except importlib.metadata.PackageNotFoundError:
    litellm = None
print(json.dumps({
    'prefix': sys.base_prefix,
    'site': sysconfig.get_path('purelib'),
    'version': list(sys.version_info[:2]),
    'architecture': platform.machine(),
    'litellm': litellm,
}))
"""
    return json.loads(subprocess.check_output([str(python), "-I", "-c", script]))


def build(args):
    if sys.platform != "darwin":
        raise SystemExit("Build this application on macOS.")
    runtime = describe(args.runtime_python)
    proxy = describe(args.proxy_python)
    if runtime["version"] != proxy["version"] or runtime["architecture"] != proxy["architecture"]:
        raise SystemExit("Use a standalone Python runtime and LiteLLM environment with the same version and architecture.")
    launcher = (SOURCE / "deploy_claude_openai.py").read_text()
    required = next(line.split('"')[1] for line in launcher.splitlines() if line.startswith("LITELLM_VERSION = "))
    if proxy["litellm"] != required:
        raise SystemExit(f"Build with a clean environment containing litellm[proxy]=={required}.")

    args.output.mkdir(parents=True, exist_ok=True)
    destination = args.output / f"{PRODUCT}.app"
    archive = args.output / f"Claude-OpenAI-macOS-{runtime['architecture']}.zip"
    if destination.exists() or archive.exists():
        raise SystemExit("Use an empty build output directory.")
    with tempfile.TemporaryDirectory(dir=args.output) as staging:
        temp = Path(staging)
        app = temp / destination.name
        contents = app / "Contents"
        resources = contents / "Resources"
        bundled = resources / "python"
        (bundled / "bin").mkdir(parents=True)
        (contents / "MacOS").mkdir()
        shutil.copy2(args.runtime_python.resolve(), bundled / "bin/python3")
        shutil.copytree(
            Path(runtime["prefix"]) / "lib", bundled / "lib", symlinks=True,
            ignore=shutil.ignore_patterns("site-packages", "pkgconfig", "__pycache__", "*.py[cod]"),
        )
        py_folder = "python" + ".".join(map(str, runtime["version"]))
        packages = Path(proxy["site"])

        def ignore_proxy_files(directory, names):
            patterns = ["__pycache__", "*.py[cod]", "*.pth", "direct_url.json"]
            if Path(directory) == packages:
                patterns.extend(UNBUNDLED_PACKAGES)
            if Path(directory).relative_to(packages) in (Path("litellm"), Path("litellm/proxy")):
                patterns.append("enterprise")
            return shutil.ignore_patterns(*patterns)(directory, names)

        shutil.copytree(packages, bundled / "lib" / py_folder / "site-packages",
                        symlinks=True, ignore=ignore_proxy_files)
        shutil.copy2(args.python_license, bundled / "LICENSE.txt")
        runtime_licenses = Path(runtime["prefix"]) / "licenses"
        if runtime_licenses.is_dir():
            shutil.copytree(runtime_licenses, bundled / "licenses")

        for name in ("Start.command", "litellm", "start.py"):
            shutil.copy2(SCRIPTS / name, resources / name)
        for name in ("Start.command", "litellm"):
            (resources / name).chmod(0o755)
        shutil.copy2(SOURCE / "deploy_claude_openai.py", resources / "claude-openai")
        for name in ("setup_handoff.py", "handoff_hook.py", "README.md"):
            shutil.copy2(SOURCE / name, resources / name)
        for name in ("templates", "skills"):
            shutil.copytree(SOURCE / name, resources / name, ignore=shutil.ignore_patterns("__pycache__", "*.py[cod]"))
        for link in bundled.rglob("*"):
            if link.is_symlink() and (not link.exists() or not link.resolve().is_relative_to(bundled.resolve())):
                raise SystemExit(f"Bundled Python contains a non-portable symlink: {link.relative_to(bundled)}")

        with (contents / "Info.plist").open("wb") as output:
            plistlib.dump({
                "CFBundleName": PRODUCT,
                "CFBundleDisplayName": PRODUCT,
                "CFBundleIdentifier": "com.superqcman.claude-openai",
                "CFBundlePackageType": "APPL",
                "CFBundleExecutable": "ClaudeOpenAI",
                "LSMinimumSystemVersion": MINIMUM_MACOS,
                "CFBundleShortVersionString": args.version,
                "CFBundleVersion": args.version,
            }, output)
        subprocess.run([
            "/usr/bin/xcrun", "swiftc", "-module-cache-path", str(temp / "swift-cache"),
            "-target", f"{runtime['architecture']}-apple-macos{MINIMUM_MACOS}",
            str(SCRIPTS / "Launcher.swift"), "-o", str(contents / "MacOS/ClaudeOpenAI"),
        ], check=True)
        smoke_env = {
            "HOME": str(temp / "test-home"), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        }
        subprocess.run([str(resources / "Start.command"), "--self-test"], env=smoke_env, check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(app)], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(app)], check=True)
        subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(app), str(temp / archive.name)], check=True)
        app.rename(destination)
        (temp / archive.name).rename(archive)
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build a portable macOS Claude OpenAI application.")
    parser.add_argument("--runtime-python", type=Path, required=True, help="Executable from a relocatable macOS Python distribution.")
    parser.add_argument("--python-license", type=Path, required=True, help="License for the bundled Python distribution.")
    parser.add_argument("--proxy-python", type=Path, required=True, help="Python from a clean LiteLLM proxy environment.")
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args())
