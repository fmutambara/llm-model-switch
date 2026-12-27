#!/usr/bin/env python3
"""Start the LiteLLM proxy on http://127.0.0.1:4000, using litellm-config/config.yaml and the keys in .env.

Usage: start-litellm-proxy.py [extra litellm options]
"""
import os
import runpy
import socket
import subprocess
import sys
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path

sys.dont_write_bytecode = True
sys.path[0] = str(Path(__file__).resolve().parent / "wrapper")
from switch_settings import CONFIG, ENV_FILE, NO_CONFIG, ROOT, STATE, VENV, env_file, use_venv
del sys.path[0]  # LiteLLM must not find files in this folder

use_venv(PYTHONUNBUFFERED="1")
litellm = VENV / "bin/litellm"
if not litellm.exists():
    sys.exit(f"LiteLLM not found. Run: cd {ROOT} && uv sync")

if not CONFIG.exists():
    sys.exit(NO_CONFIG)
os.environ["PYTHON_DOTENV_DISABLED"] = "1"  # LiteLLM would read .env again, and stop at an empty DATABASE_URL
try:
    os.environ.update(env_file())
except OSError as e:
    sys.exit(f"Cannot read {ENV_FILE}: {e.strerror}. Copy .env.example to .env and fill it in.")
if not os.environ.get("OPENROUTER_API_KEY"):
    print("Note: OPENROUTER_API_KEY empty - auto and or/* models will not work")
# Your GitHub Copilot login. Without this, LiteLLM creates a github_copilot folder next to this file.
os.environ.setdefault("GITHUB_COPILOT_TOKEN_DIR", str(STATE / "github_copilot"))

if os.environ.get("DATABASE_URL"):  # optional, see the README. LiteLLM creates its tables itself
    os.environ["PATH"] = f"{VENV}/bin:{os.environ['PATH']}"
    # Prisma, which LiteLLM uses for its database, has to be prepared once for every version
    schema = Path(find_spec("litellm").origin).parent / "proxy/schema.prisma"
    prepared, wanted = VENV / "prisma-prepared", f"// prisma {version('prisma')}\n{schema.read_text()}"
    if not prepared.exists() or prepared.read_text() != wanted:
        print("Preparing the database, only needed the first time and after an update...")
        result = subprocess.run([VENV / "bin/prisma", "generate", "--schema", schema], capture_output=True, text=True)
        if result.returncode:
            sys.exit(f"Cannot prepare the database:\n{result.stdout}{result.stderr}")
        prepared.write_text(wanted)
else:
    os.environ.pop("DATABASE_URL", None)  # LiteLLM would try to use an empty address


def in_use(port):
    """LiteLLM's own check has no time limit. On WSL with mirrored networking, a free port does not answer, and
    LiteLLM would wait two minutes before it starts."""
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("localhost", port)) == 0


try:
    from litellm.proxy.proxy_cli import ProxyInitializationHelpers
    ProxyInitializationHelpers.is_port_in_use = staticmethod(in_use)
except ImportError:
    pass  # another LiteLLM version: start it unchanged

sys.argv = [str(litellm), "--config", str(CONFIG), "--host", "127.0.0.1", "--port", "4000", *sys.argv[1:]]
runpy.run_path(str(litellm), run_name="__main__")
