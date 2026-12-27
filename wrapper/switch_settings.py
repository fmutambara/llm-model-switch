"""Settings shared by llm-model-switch and start-litellm-proxy.py."""
import os
import re
import shlex
import sys
from pathlib import Path

HOME = Path.home()
ROOT = HOME / ".config/llm-model-switch"
EXAMPLE = ROOT / "litellm-config/config.example.yaml"
NO_CONFIG = """No config.yaml yet. Make one with:
  llm-model-switch setup              questions about your keys, models and settings
  llm-model-switch config example     a copy of config.example.yaml"""
VENV = ROOT / ".venv"  # made by `uv sync`
CONFIG = ROOT / "litellm-config/config.yaml"
ENV_FILE = Path(os.environ.get("LITELLM_ENV_FILE") or ROOT / ".env")
# Switches, also read by shell.sh. Files named after a target (see llm-model-switch) hold the model chosen with `on`.
STATE = ROOT / "state"
LOCAL = "http://localhost:4000"


class Problem(Exception):
    """Something the user has to know about. Printed without a traceback."""


def use_venv(**env):
    """Start this program again with the Python in .venv, which has LiteLLM and PyYAML. Does nothing without a .venv."""
    python = VENV / "bin/python"
    if python.exists() and Path(sys.prefix).resolve() != VENV.resolve():
        os.execve(python, [str(python), os.path.abspath(sys.argv[0]), *sys.argv[1:]], {**os.environ, **env})


def env_file():
    """Everything in .env."""
    values = {}
    for line in ENV_FILE.read_text().splitlines():
        key, sep, rest = line.strip().removeprefix("export ").partition("=")
        if not sep or key.startswith("#"):
            continue
        value = rest.strip()
        if value[:1] in ("'", '"'):
            try:
                value = shlex.split(value, comments=True)[0]
            except ValueError:  # a quote that is not closed
                pass
        else:
            value = re.sub(r"(^|\s)#.*", "", value).strip()
        values[key] = value
    return values


def env_value(name):
    """A setting from .env, or an empty text."""
    try:
        return env_file().get(name, "")
    except OSError:
        return ""


def read_state(name):
    try:
        return (STATE / name).read_text().strip()
    except FileNotFoundError:
        return ""


def write_state(name, value=""):
    STATE.mkdir(exist_ok=True)
    (STATE / name).write_text(f"{value}\n")


# These can be set in front of a command for one chat, with a switch, or in .env. The first one found wins.

def address():
    tunnel = "" if (STATE / "tunnel-off").exists() else env_value("LITELLM_PUBLIC_URL")
    return os.environ.get("LITELLM_URL") or env_value("LITELLM_URL") or tunnel or LOCAL


def model_of(target):
    return os.environ.get("LITELLM_MODEL") or read_state(target) or env_value("LITELLM_MODEL") or "auto"


def compact_at():
    value = os.environ.get("LITELLM_COMPACT_AT") or read_state("compact-at") or env_value("LITELLM_COMPACT_AT")
    return int(value) if re.fullmatch(r"[1-9]\d*", value) else 120000
