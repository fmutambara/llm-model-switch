"""on, off, claude, copilot, tunnel and status."""
from conftest import LOCAL, PUBLIC, uses_login


def model(settings):
    return settings.get("ANTHROPIC_MODEL") or settings.get("COPILOT_MODEL") or "login"


def vscode_is_on(home):
    return "wrapper/llm-model-switch" in home.settings.read_text()


def test_off_when_already_off(home):
    before = home.settings.read_text()
    output = home.command("off").output
    assert output.count("already off") == 3 and "Reload" not in output
    assert home.settings.read_text() == before
    assert model(home.claude()) == "login"


def test_on_switches_everything(home):
    home.command("on")
    assert vscode_is_on(home)
    for settings in (home.claude("'a b'"), home.vscode("a b"), home.copilot("'a b'")):
        assert model(settings) == "auto" and settings["ARGS"] == "a b"


def test_on_keeps_the_rest_of_bashrc(home):
    home.command("on")
    assert home.bashrc.read_text().splitlines()[0] == "export FROM_BASHRC=1"


def test_on_twice(home):
    home.command("on")
    output = home.command("on").output
    assert output.count("already on") == 3 and "Reload" not in output
    assert home.bashrc.read_text().count("added by llm-model-switch") == 1


def test_off_puts_everything_back(home):
    before = home.settings.read_text()
    home.command("on", "or/free")
    assert [model(home.claude()), model(home.vscode()), model(home.copilot())] == ["or/free"] * 3
    home.command("off")
    assert uses_login(home.claude()) and uses_login(home.copilot())
    assert home.settings.read_text() == before


def test_each_target_has_its_own_model(home):
    home.command("on")
    output = home.command("claude", "vscode", "on", "or/luna").output
    assert "or/luna" in output and "already" not in output
    assert [model(home.vscode()), model(home.claude())] == ["or/luna", "auto"]
    home.command("claude", "cli", "on", "or/free")
    assert [model(home.vscode()), model(home.claude()), model(home.copilot())] == ["or/luna", "or/free", "auto"]
    status = home.command("status").stdout
    assert "Claude CLI:      LiteLLM (or/free)" in status
    assert "Claude VS Code:  LiteLLM (or/luna)" in status


def test_claude_cli_off_changes_only_the_terminal(home):
    home.command("on")
    home.command("claude", "cli", "off")
    assert uses_login(home.claude()) and vscode_is_on(home) and model(home.copilot()) == "auto"


def test_copilot_on_changes_only_copilot(home):
    home.command("copilot", "on")
    assert model(home.copilot()) == "auto" and uses_login(home.claude()) and not vscode_is_on(home)
    home.command("copilot", "on", "or/luna")
    assert model(home.copilot()) == "or/luna"


def test_claude_on_and_off_leave_copilot_alone(home):
    home.command("copilot", "on", "or/luna")
    home.command("claude", "on")
    assert [model(home.claude()), model(home.vscode()), model(home.copilot())] == ["auto", "auto", "or/luna"]
    home.command("claude", "off")
    assert uses_login(home.claude()) and not vscode_is_on(home) and model(home.copilot()) == "or/luna"


def test_chat_on_one_model_ignores_the_switches(home):
    home.command("on", "or/free")
    assert "ANTHROPIC_MODEL=or/ling-flash\n" in home.command("or/ling-flash").stdout


def test_unknown_model_changes_nothing(home):
    home.command("claude", "vscode", "on", "or/luna")
    result = home.command("on", "or/typo")
    assert result.returncode != 0 and "Unknown model" in result.stderr
    assert uses_login(home.claude()) and model(home.vscode()) == "or/luna"


def test_missing_on_or_off_shows_help(home):
    result = home.command("claude", "cli")
    assert result.returncode != 0 and "claude cli on [model] | off" in result.output


def test_open_terminal_switches_at_once(home):
    home.command("on")
    command = "~/.config/llm-model-switch/wrapper/llm-model-switch"
    show = "claude | grep -c ANTHROPIC_MODEL=or/luna"
    result = home.terminal(f"{command} on or/luna >/dev/null; {show}; {command} off >/dev/null; {show}; {command} on or/luna >/dev/null; {show}")
    assert result.stdout.split() == ["1", "0", "1"]


def test_terminal_that_is_not_ready_is_told_so(home):
    assert "source ~/.bashrc" in home.command("claude", "cli", "on").output
    assert "NOT in this terminal" in home.command("status").output
    command = "~/.config/llm-model-switch/wrapper/llm-model-switch"
    assert "NOT in this" not in home.terminal(f"{command} claude cli on; {command} status").output


def test_older_bashrc_line_is_replaced(home):
    home.bashrc.write_text("keep=1\nexport LLM_MODEL_SWITCH_SHELL=1; function claude { :; }  # added by llm-model-switch\n")
    home.command("claude", "cli", "on")
    lines = home.bashrc.read_text().splitlines()
    assert len(lines) == 2 and lines[0] == "keep=1"
    assert model(home.claude()) == "auto"


def test_no_vscode(home):
    home.settings.unlink()
    for folder in (home.path / ".vscode-server/data/Machine", home.path / ".vscode-server/data", home.path / ".vscode-server"):
        folder.rmdir()
    assert "VS Code not found" in home.command("on").output
    assert model(home.claude()) == "auto"
    assert not (home.path / ".config/Code").exists()


def test_no_copilot_cli(home):
    (home.programs / "copilot").unlink()
    assert "Copilot CLI: skipped, not installed" in home.command("on").output
    assert model(home.claude()) == "auto"


def test_tunnel(home):
    home.command("on")
    assert home.command("tunnel", "on").stdout.startswith("Already on.")
    assert f"{PUBLIC} (tunnel on)" in home.command("status").stdout
    home.command("tunnel", "off")
    assert [home.claude()["ANTHROPIC_BASE_URL"], home.vscode()["ANTHROPIC_BASE_URL"]] == [LOCAL, LOCAL]
    assert f"{LOCAL} (tunnel off)" in home.command("status").stdout
    home.command("tunnel", "on")
    assert home.claude()["ANTHROPIC_BASE_URL"] == PUBLIC


def test_status_shows_the_database(home):
    assert "Database:        off" in home.command("status").stdout
    with home.env_file.open("a") as f:
        f.write("DATABASE_URL=postgresql://user:secret@db.test/x\n")
    status = home.command("status").stdout
    assert f"Database:        on, dashboard at {LOCAL}/ui" in status and "secret" not in status


def test_tunnel_without_a_hostname(home):
    home.env_file.write_text("LITELLM_MASTER_KEY=k\n")
    result = home.command("tunnel", "on")
    assert result.returncode != 0 and "LITELLM_PUBLIC_URL" in result.stderr
