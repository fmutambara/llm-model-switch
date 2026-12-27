"""`reload` checks config.yaml, then restarts the proxy. systemctl is a stand-in, so no proxy is restarted."""
import os
import pty
import subprocess

import pytest


@pytest.fixture
def reload(home):
    calls = home.path / "calls"
    home.program("systemctl", f'''
        [ "$2" = cat ] && exit "${{NO_SERVICE:-0}}"
        [ "$2" = show ] && echo "${{CRASHES:-0}}" && exit
        echo "$*" >>"{calls}"''')

    def run(**env):
        result = home.command("reload", **{"RELOAD_TIMEOUT": "0", **env})
        result.restarted = calls.exists() and "--user restart litellm" in calls.read_text()
        return result
    return run


def test_good_config_restarts(reload):
    result = reload()
    assert result.returncode == 0 and result.restarted and "ready" in result.output


@pytest.mark.parametrize("config, message", [
    ("model_list: [yaml", "cannot be read"),
    ("", "missing or misplaced"),
    ("model_list:\n  - model_name: a\n", "litellm_params"),
    ("model_list:\n  - {model_name: a, litellm_params: {model: x/a}}\nrouter_settings: {fallbacks: [{a: [b]}]}\n", "b (in fallbacks)"),
], ids=["broken YAML", "empty", "incomplete model", "unknown fallback"])
def test_mistakes_are_refused(home, reload, config, message):
    home.config.write_text(config)
    result = reload()
    assert result.returncode != 0 and not result.restarted
    assert message in result.output and "Not restarted" in result.output


def test_missing_config_explains_what_to_do(home, reload):
    home.config.unlink()
    for result in (reload(), home.command(), home.command("or/luna")):
        assert result.returncode != 0 and "llm-model-switch setup" in result.stderr and "Traceback" not in result.stderr


def test_unknown_model_in_a_tier_is_refused(home, reload):
    text = home.config.read_text()
    assert "SIMPLE:    [" in text
    home.config.write_text(text.replace("SIMPLE:    [", "SIMPLE:    [or/typo, "))
    result = reload()
    assert not result.restarted and "or/typo (in tier SIMPLE)" in result.output


def test_first_start_with_a_database_takes_longer(home, reload):
    assert "new database" not in reload().output
    home.env_file.write_text("DATABASE_URL=postgresql://user:secret@db.test/x\n")
    output = reload().output
    assert "new database" in output and "secret" not in output


def test_no_systemd_service(reload):
    result = reload(NO_SERVICE="1")
    assert result.returncode != 0 and not result.restarted and "not a systemd service" in result.output


def test_spinner_only_in_a_terminal(home, reload):
    assert "Starting 0:" not in reload().output
    screen, terminal = pty.openpty()
    env = {"HOME": str(home.path), "PATH": f"{home.programs}:/usr/bin:/bin", "VSCODE_USER_DIR": str(home.menu.parent)}
    subprocess.run([home.root / "wrapper/llm-model-switch", "reload"], env=env, stdout=terminal, timeout=30, check=True)
    os.close(terminal)
    shown = os.read(screen, 10000).decode()
    os.close(screen)
    assert "Starting 0:0" in shown and "\r\033[KThe proxy is ready" in shown


def test_proxy_does_not_come_up(reload):
    result = reload(CURL_EXIT="7")
    assert result.returncode != 0 and "did not start" in result.output


def test_crashing_proxy_is_reported_at_once(reload):
    result = reload(CURL_EXIT="7", CRASHES="2", RELOAD_TIMEOUT="25")
    assert result.returncode != 0 and "stops right after" in result.output
