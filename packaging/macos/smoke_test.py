import os
from pathlib import Path
import subprocess
import sys
import tempfile


CLAUDE_FIXTURE = """import json
import os
import sys
from urllib.request import Request, urlopen

if sys.argv[1:] == ['--version']:
    print('2.1.332 (Claude Code fixture)')
    raise SystemExit(0)

url = os.environ['ANTHROPIC_BASE_URL']
assert url.startswith('http://127.0.0.1:')
request = Request(url + '/v1/models', headers={'Authorization': 'Bearer ' + os.environ['ANTHROPIC_AUTH_TOKEN']})
with urlopen(request, timeout=10) as response:
    choices = {item['id'] for item in json.load(response)['data']}
model = os.environ['ANTHROPIC_MODEL']
assert model in choices and 'OPENAI_API_KEY' not in os.environ
print(json.dumps({'result': 'OPENAI_OK', 'modelUsage': {model: {}}}))
"""


def smoke(archive):
    with tempfile.TemporaryDirectory(prefix="claude-openai-app-test-") as temporary:
        root = Path(temporary)
        relocated = root / "Relocated application"
        relocated.mkdir()
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(relocated)], check=True)
        app = relocated / "Claude OpenAI.app"
        resources = app / "Contents/Resources"
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(app)], check=True)
        bundled_python = resources / "python/bin/python3"
        subprocess.run([str(bundled_python), "-I", "-B", "-c",
                        "from importlib.util import find_spec; "
                        "assert all(find_spec(name) is None for name in "
                        "('litellm_enterprise', 'psycopg', 'psycopg_binary'))"], check=True)
        profile = root / "Clean home"
        bin_dir = profile / ".local/bin"
        bin_dir.mkdir(parents=True)
        fixture = root / "fake_claude.py"
        fixture.write_text(CLAUDE_FIXTURE)
        cli = bin_dir / "claude"
        cli.write_text('#!/bin/sh\nexec "$BUNDLED_PYTHON" -I -B "$CLAUDE_FIXTURE" "$@"\n')
        cli.chmod(0o700)
        env = {
            "HOME": str(profile), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "OPENAI_API_KEY": "sk-local-fixture-only", "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "BUNDLED_PYTHON": str(bundled_python), "CLAUDE_FIXTURE": str(fixture),
            "PYTHONHOME": "/no-external-python", "PYTHONPATH": "/no-external-packages",
        }
        subprocess.run([str(resources / "Start.command"), "--check"], env=env, check=True, timeout=100)


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve(strict=True))
