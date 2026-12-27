"""How start-litellm-proxy.py starts LiteLLM. A stand-in takes the place of LiteLLM, and prints the settings it was given."""
import shutil
import venv

import pytest
from conftest import REPO, given


@pytest.fixture
def start(home):
    shutil.copy(REPO / "start-litellm-proxy.py", home.root)
    (home.root / ".venv").unlink()
    venv.create(home.root / ".venv", symlinks=True)
    (home.root / ".venv/bin/litellm").write_text(
        "import os, sys\nprint('ARGS=' + ' '.join(sys.argv[1:]))\nfor item in os.environ.items():\n    print('='.join(item))\n")
    return lambda *args: home.run(str(home.root / "start-litellm-proxy.py"), *args)


def test_starts_with_your_config_and_keys(home, start):
    litellm = given(start("--debug"))
    assert litellm["ARGS"] == f"--config {home.config} --host 127.0.0.1 --port 4000 --debug"
    assert litellm["LITELLM_MASTER_KEY"] == "test-key" and litellm["OPENROUTER_API_KEY"] == "other-key"
    assert litellm["GITHUB_COPILOT_TOKEN_DIR"] == str(home.root / "state/github_copilot")


def test_empty_database_address_is_left_out(home, start):
    """LiteLLM stops when it is empty, and must not find it by reading .env itself."""
    home.env_file.write_text("LITELLM_MASTER_KEY=k\nDATABASE_URL=\n")
    litellm = given(start())
    assert "DATABASE_URL" not in litellm and litellm["PYTHON_DOTENV_DISABLED"] == "1"


def test_missing_env_file(home, start):
    home.env_file.unlink()
    result = start()
    assert result.returncode != 0 and "Copy .env.example to .env" in result.stderr


def test_missing_config(home, start):
    home.config.unlink()
    result = start()
    assert result.returncode != 0 and "llm-model-switch setup" in result.stderr


def test_litellm_is_not_installed(home, start):
    (home.root / ".venv/bin/litellm").unlink()
    result = start()
    assert result.returncode != 0 and "uv sync" in result.stderr


def test_setting_with_spaces(home, start):
    home.env_file.write_text("LITELLM_MASTER_KEY=k\nSOME_SETTING=Jane Doe,Jane\n")
    assert given(start())["SOME_SETTING"] == "Jane Doe,Jane"
