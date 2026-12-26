#!/usr/bin/env python3
"""Start the LiteLLM proxy on http://127.0.0.1:4000, using litellm-config/config.yaml and the keys in .env.

Usage: start-litellm-proxy.py [extra litellm options]
"""
import os
import runpy
import socket
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path[0] = str(Path(__file__).resolve().parent / "wrapper")
from switch_settings import CONFIG, ENV_FILE, ROOT, STATE, VENV, env_file, use_venv
del sys.path[0]  # LiteLLM must not find files in this folder

use_venv(PYTHONUNBUFFERED="1")
litellm = VENV / "bin/litellm"
if not litellm.exists():
    sys.exit(f"LiteLLM not found. Run: cd {ROOT} && uv sync")

try:
    os.environ.update(env_file())
except OSError as e:
    sys.exit(f"Cannot read {ENV_FILE}: {e.strerror}. Copy .env.example to .env and fill it in.")
if not os.environ.get("OPENROUTER_API_KEY"):
    print("Note: OPENROUTER_API_KEY empty - only copilot/* models will work")
# Your GitHub Copilot login. Without this, LiteLLM creates a github_copilot folder next to this file.
os.environ.setdefault("GITHUB_COPILOT_TOKEN_DIR", str(STATE / "github_copilot"))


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
