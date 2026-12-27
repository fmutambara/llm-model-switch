"""How a chat is connected: through LiteLLM, with your normal login, or not at all."""
import pytest
import yaml
from conftest import LOCAL, PUBLIC, REPO, given, uses_login

CLAUDE_MODELS = ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL")


def test_claude_uses_litellm(home):
    claude = home.vscode("--flag", "a b")
    assert claude["ANTHROPIC_BASE_URL"] == PUBLIC
    assert claude["ANTHROPIC_AUTH_TOKEN"] == "test-key"
    assert [claude[name] for name in CLAUDE_MODELS] == ["auto"] * 4
    assert claude["ARGS"] == "--flag a b"


def test_copilot_uses_litellm(home):
    copilot = given(home.command("run", "copilot", "-p", "a b"))
    assert copilot["COPILOT_PROVIDER_BASE_URL"] == f"{PUBLIC}/v1"
    assert copilot["COPILOT_PROVIDER_API_KEY"] == "test-key"
    assert copilot["COPILOT_MODEL"] == "auto"
    assert copilot["ARGS"] == "-p a b"


def test_other_keys_are_not_passed_on(home):
    claude = home.vscode(ANTHROPIC_API_KEY="your-own-key")
    assert "other-key" not in claude.values()
    assert "ANTHROPIC_API_KEY" not in claude


def test_model_and_address_for_one_chat(home):
    claude = home.vscode(LITELLM_MODEL="or/luna", LITELLM_URL="http://example.test")
    assert [claude[name] for name in CLAUDE_MODELS] == ["or/luna"] * 4
    assert claude["ANTHROPIC_BASE_URL"] == "http://example.test"


def test_address_order(home):
    """In front of the command, then LITELLM_URL in .env, then LITELLM_PUBLIC_URL, then this computer."""
    home.env_file.write_text("LITELLM_MASTER_KEY=k\n")
    assert home.vscode()["ANTHROPIC_BASE_URL"] == LOCAL
    home.env_file.write_text(f"LITELLM_MASTER_KEY=k\nLITELLM_PUBLIC_URL={PUBLIC}\n")
    assert home.vscode()["ANTHROPIC_BASE_URL"] == PUBLIC
    home.env_file.write_text(f"LITELLM_MASTER_KEY=k\nLITELLM_PUBLIC_URL={PUBLIC}\nLITELLM_URL=http://file.test\n")
    assert home.vscode()["ANTHROPIC_BASE_URL"] == "http://file.test"
    assert home.vscode(LITELLM_URL="http://shell.test")["ANTHROPIC_BASE_URL"] == "http://shell.test"


@pytest.mark.parametrize("line, value", [
    ('"k 1"  # note', "k 1"), ("'k#1'", "k#1"), ("k 1", "k 1"), ("k 1  # note", "k 1"), ("k#1", "k#1"), ("k'1", "k'1"), ("'k1", "'k1"), (" k=1 ", "k=1"),
    (r"k\1", r"k\1"),
])
def test_env_file_can_have_spaces_quotes_and_comments(home, line, value):
    home.env_file.write_text(f"# LITELLM_MASTER_KEY=old\nexport LITELLM_MASTER_KEY={line}\n")
    assert home.vscode()["ANTHROPIC_AUTH_TOKEN"] == value


@pytest.mark.parametrize("line", ["", "  ", '""', "# note", "  # note"])
def test_empty_setting_in_env_file(home, line):
    home.env_file.write_text(f"LITELLM_MASTER_KEY={line}\n")
    assert uses_login(home.vscode())


@pytest.mark.parametrize("code", ["000", "502", "530"])
def test_proxy_down_uses_your_login(home, code):
    result = home.command(str(home.programs / "claude"), "x", CURL_CODE=code)
    assert uses_login(given(result))
    assert "normal Claude login" in result.stderr


def test_proxy_down_in_the_terminal(home):
    claude = given(home.command("run", "claude", "-c", CURL_CODE="000"))
    assert uses_login(claude) and claude["ARGS"] == "-c"


def test_no_env_file_uses_your_login(home):
    home.env_file.unlink()
    assert uses_login(home.vscode())


def test_chats_start_without_venv(home):
    """For example before `uv sync`, or while it runs."""
    (home.root / ".venv").unlink()
    assert home.vscode()["ANTHROPIC_MODEL"] == "auto"


def test_empty_key_uses_your_login(home):
    home.env_file.write_text("LITELLM_MASTER_KEY=\n")
    assert uses_login(home.vscode())


@pytest.mark.parametrize("code", ["401", "404"])
def test_wrong_setup_stops_with_an_error(home, code):
    """On stderr only: VS Code reads stdout as chat data."""
    result = home.command(str(home.programs / "claude"), CURL_CODE=code)
    assert (result.returncode, result.stdout) == (1, "") and result.stderr


@pytest.mark.parametrize("code", ["000", "502"])
def test_chosen_model_never_falls_back_to_your_login(home, code):
    result = home.command("or/luna", CURL_CODE=code)
    assert (result.returncode, result.stdout) == (1, "") and result.stderr


def test_terminal_arguments(home):
    assert given(home.command("run", "claude"))["ARGS"] == ""
    assert given(home.command("run", "claude", "-c", "-p", "a b"))["ARGS"] == "-c -p a b"


def test_chat_on_one_model(home):
    claude = given(home.command("or/ling-flash", "-c"))
    assert claude["ANTHROPIC_MODEL"] == "or/ling-flash"
    assert claude["ARGS"] == "--model or/ling-flash -c"


# Claude Code's window is 29000 larger than the compact point, because it compacts that much before the end

def test_compact_default(home):
    home.command("copilot", "on")
    assert home.vscode()["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "149000"
    assert home.copilot()["COPILOT_PROVIDER_MAX_PROMPT_TOKENS"] == "120000"


def test_compact_applies_to_claude_and_copilot(home):
    home.command("copilot", "on")
    home.command("compact", "90k")
    assert home.vscode()["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "119000"
    assert home.copilot()["COPILOT_PROVIDER_MAX_PROMPT_TOKENS"] == "90000"
    assert "90000 tokens" in home.command("status").stdout


def test_compact_for_one_chat(home):
    home.command("compact", "90k")
    assert home.vscode(LITELLM_COMPACT_AT="100000")["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "129000"


@pytest.mark.parametrize("value", ["70999", "171001", "abc", "9999999999999999999"])
def test_compact_refuses(home, value):
    home.command("compact", "90k")
    assert home.command("compact", value).returncode != 0
    assert home.vscode()["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "119000"


def test_models_without_a_key_are_left_out(home):
    menu = home.command("typo").output
    assert "openai/luna" in menu and "deepinfra/glm" in menu
    home.env_file.write_text("LITELLM_MASTER_KEY=k\nOPENROUTER_API_KEY=k\nOPENAI_API_KEY=\n")  # empty, and not there at all
    menu = home.command("typo").output
    assert "openai/" not in menu and "deepinfra/" not in menu
    assert "or/luna" in menu and "copilot/" in menu and "auto" in menu
    for model, key in (("openai/luna", "OPENAI_API_KEY"), ("deepinfra/glm", "DEEPINFRA_API_KEY")):
        result = home.command(model)
        assert result.returncode != 0 and f"needs {key}" in result.output


def test_prices_in_config_are_numbers():
    """YAML reads a price such as 1e-6, without a dot, as text. The budget would not count it."""
    models = [m["litellm_params"] for m in yaml.safe_load((REPO / "litellm-config/config.example.yaml").read_text())["model_list"]]
    prices = [value for m in models for name, value in m.items() if "cost" in name]
    assert prices and all(isinstance(price, float) and 0 < price < 1e-3 for price in prices)
