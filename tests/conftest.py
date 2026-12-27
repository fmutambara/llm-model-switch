"""Every test gets a `home`: a new temporary home folder with a copy of llm-model-switch and stand-ins for curl, systemctl,
claude and copilot. Nothing here touches your own settings, calls a model or needs a key or a running proxy."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PUBLIC = "https://public.test"
LOCAL = "http://localhost:4000"
NOBODY = "nobody://"  # fails at once, so that no test asks a real provider. On WSL, a free port does not answer
PROVIDERS = ("OPENROUTER_API_BASE", "OPENAI_API_BASE", "DEEPINFRA_API_BASE", "GITHUB_COPILOT_API_BASE")


class Home:
    def __init__(self, path):
        self.path = path
        self.root = path / ".config/llm-model-switch"
        self.config = self.root / "litellm-config/config.yaml"
        self.env_file = self.root / ".env"
        self.bashrc = path / ".bashrc"
        self.settings = path / ".vscode-server/data/Machine/settings.json"  # Claude Code in VS Code
        self.menu = path / "windows/chatLanguageModels.json"  # Copilot in VS Code. No folder: VS Code not found
        self.programs = path / "programs"

        for folder in ("wrapper", "litellm-config"):
            shutil.copytree(REPO / folder, self.root / folder, ignore=shutil.ignore_patterns("__pycache__", "config.yaml*"))
        shutil.copy(self.config.with_name("config.example.yaml"), self.config)  # not your own
        self.env_file.write_text(
            "LITELLM_MASTER_KEY=test-key\n"
            "OPENROUTER_API_KEY=other-key\n"
            "OPENAI_API_KEY=a\n"
            "DEEPINFRA_API_KEY=b\n"
            f"LITELLM_PUBLIC_URL={PUBLIC}\n")
        self.bashrc.write_text("export FROM_BASHRC=1")  # no newline at the end
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text('{\n    "a": 1\n}\n')
        (self.root / ".venv").symlink_to(sys.prefix)  # the one these tests run in

        self.programs.mkdir()
        self.program("curl", 'printf "${CURL_CODE:-400}"; exit "${CURL_EXIT:-0}"')
        for name in ("claude", "copilot"):  # print the settings they were given
            self.program(name, 'env; echo "ARGS=$*"')

    def program(self, name, script):
        file = self.programs / name
        file.write_text(f"#!/bin/sh\n{script}\n")
        file.chmod(0o755)

    def run(self, *command, **env):
        """Run a command. Its result has stdout, stderr, returncode, and output (stdout and stderr together)."""
        env = {"HOME": str(self.path), "VSCODE_USER_DIR": str(self.menu.parent), "PATH": f"{self.programs}:/usr/bin:/bin",
               **dict.fromkeys(PROVIDERS, NOBODY), **env}
        result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        result.output = result.stdout + result.stderr
        return result

    def command(self, *args, **env):
        return self.run(str(self.root / "wrapper/llm-model-switch"), *args, **env)

    def terminal(self, command, **env):
        """Run a command in a newly opened terminal."""
        return self.run("bash", "-c", f". ~/.bashrc; {command}", **env)

    # The settings each program is started with

    def claude(self, args="", **env):
        return given(self.terminal(f"claude {args}", **env))

    def copilot(self, args="", **env):
        return given(self.terminal(f"copilot {args}", **env))

    def vscode(self, *args, **env):
        """VS Code starts llm-model-switch with the full path of its own Claude Code."""
        return given(self.command(str(self.programs / "claude"), *args, **env))

    def menu_groups(self):
        return {group["name"]: group for group in json.loads(self.menu.read_text())}


def given(result):
    """What a stand-in printed, as a dictionary."""
    assert result.returncode == 0, result.output
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def uses_login(settings):
    return not any(name.startswith(("ANTHROPIC_", "COPILOT_")) for name in settings)


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path)
