"""`setup`, `config` and `models`. A local server stands in for the providers, and a stand-in for InquirerPy answers the questions."""
import json
import os
import pty
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml
from conftest import PROVIDERS, REPO


def copilot(name, *apis):
    return {"id": name, "model_picker_enabled": True, "supported_endpoints": apis, "capabilities": {"type": "chat"}}


class Providers:
    """Offers every model in the example, and a few more."""
    def __init__(self, home):
        self.home = home
        self.offers = {"github_copilot": [copilot("claude-haiku-5.5", "/chat/completions"), copilot("grok-4.7", "/responses")],
                       "openai": [{"id": "text-embedding-3-small"}, {"id": "gpt-4o-2024-11-20"}],
                       "deepinfra": [{"id": "new/Priced", "metadata": {"tags": ["chat"], "pricing": {"input_tokens": 1.19, "output_tokens": 3.74}}},
                                     {"id": "new/Painter", "metadata": {"tags": ["image-gen"]}}],
                       "openrouter": [{"id": "maker/new:free"}, {"id": "maker/no-tools", "supported_parameters": ["stop"]},
                                      {"id": "openai/gpt-6-luna", "canonical_slug": "openai/gpt-6-luna-20260922"}, {"id": "openrouter/free"}]}
        for m in self.models(home.config.with_name("config.example.yaml")).values():
            provider, _, name = m["litellm_params"]["model"].partition("/")
            if provider in ("openai", "deepinfra", "openrouter") and name not in ("free", "openai/gpt-6-luna-20260922"):
                self.offers[provider].append({"id": name})
        login = home.root / "state/github_copilot/access-token"
        login.parent.mkdir(parents=True)
        login.write_text("my-token")

    def without(self, provider, name):
        self.offers[provider] = [m for m in self.offers[provider] if m["id"] != name]

    def run(self, *args):
        return self.home.command(*args, **self.env)

    def models(self, path=None):
        return {m["model_name"]: m for m in yaml.safe_load((path or self.home.config).read_text())["model_list"]}

    def files(self):
        return {path.name for path in self.home.config.parent.iterdir()} - {"__pycache__"}


@pytest.fixture
def providers(home):
    offered = Providers(home)

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            models = offered.offers.get(self.path.split("/")[1])
            self.send_response(models if isinstance(models, int) else 200 if models is not None else 500)
            self.end_headers()
            self.wfile.write(json.dumps({"data": models}).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    offered.env = {name: f"http://127.0.0.1:{server.server_port}/{name.removesuffix('_API_BASE').lower()}" for name in PROVIDERS}
    yield offered
    server.shutdown()
    server.server_close()


def test_example(home, providers):
    home.config.unlink()
    assert providers.run("config", "example").returncode == 0
    example = home.config.with_name("config.example.yaml").read_text()
    assert home.config.read_text() == example
    files = providers.files()
    home.config.write_text(example + "# mine\n")
    providers.run("config", "example")
    assert home.config.read_text() == example and providers.files() == files


INQUIRER = '''
import json, os
ANSWERS = json.loads(os.environ["ANSWERS"])

class Question:
    def __init__(self, kind, settings):
        self.kind, self.settings = kind, settings

    def execute(self):
        s = self.settings
        choices = {getattr(c, "name", c): c for c in s.get("choices", [])}
        ticked = [c.value for c in choices.values() if getattr(c, "enabled", False)]
        values = [getattr(c, "value", c) for c in choices.values()]
        result = (ticked or values[:1] if s.get("multiselect") else values[0]) if self.kind == "fuzzy" else s.get("default", "")
        for part, answer in ANSWERS.items():
            if part in s["message"]:
                if answer == "STOP":
                    raise KeyboardInterrupt
                result = answer
        print("Q", json.dumps([self.kind, s["message"], [getattr(c, "value", c) for c in choices.values()], ticked]))
        print("SHOWN", s["message"], "|", " | ".join(map(str, choices)))
        if s.get("validate") and not s["validate"](result):
            raise SystemExit("INVALID " + s["message"])
        return result

def __getattr__(kind):
    return lambda **settings: Question(kind, settings)
'''


@pytest.fixture
def setup(home, providers):
    """Runs setup in a terminal. Answers are {part of the question: answer}; the others keep what is ticked or filled in."""
    package = home.path / "stand-in/InquirerPy"
    (package / "base").mkdir(parents=True)
    for file in ("__init__.py", "base/__init__.py"):
        (package / file).touch()
    (package / "inquirer.py").write_text(INQUIRER)
    (package / "base/control.py").write_text("class Choice:\n    def __init__(self, value, name=None, enabled=False):\n"
                                             "        self.value, self.name, self.enabled = value, name, enabled\n")

    home.program("systemctl", f'''
        [ "$2" = cat ] && exit "${{NO_SERVICE:-0}}"
        [ "$2" = show ] && echo 0 && exit
        echo "$*" >>"{home.path}/calls"''')
    home.root.joinpath("start-litellm-proxy.py").write_text("#!/bin/sh\necho PROXY STARTED\n")
    home.root.joinpath("start-litellm-proxy.py").chmod(0o755)

    def run(*command, **answers):
        screen, terminal = pty.openpty()
        env = {"HOME": str(home.path), "PATH": f"{home.programs}:/usr/bin:/bin", "PYTHONPATH": str(package.parent),
               "ANSWERS": json.dumps(answers.pop("answers", {})), "VSCODE_USER_DIR": str(home.menu.parent), **providers.env, **answers}
        result = subprocess.run([home.root / "wrapper/llm-model-switch", *(command or ["setup"])], env=env, stdin=terminal, capture_output=True, text=True, timeout=30)
        os.close(terminal)
        os.close(screen)
        calls = home.path / "calls"
        result.restarted = calls.exists() and "--user restart litellm" in calls.read_text()
        result.questions = [json.loads(line[2:]) for line in result.stdout.splitlines() if line.startswith("Q ")]
        assert "Traceback" not in result.stderr, result.stderr
        return result
    return run


FIRST = {"Which providers": ["copilot", "or"], "Copilot models": ["copilot/grok-4.7"], "OpenRouter models": ["or/maker/new:free", "or/luna"],
         "SIMPLE": ["or/maker/new:free"], "MEDIUM": ["or/luna"], "COMPLEX": ["or/luna"], "REASONING": ["copilot/grok-4.7"],
         "When a model fails": True, "Models to try": ["or/luna"], "dollars": "5", "after": "7d", "database": "", "address": ""}


def config_of(home):
    return yaml.safe_load(home.config.read_text())


def test_first_setup_has_only_what_you_choose(home, providers, setup):
    home.config.unlink()
    result = setup(answers=FIRST)
    assert result.returncode == 0 and result.restarted and "The proxy is ready" in result.stdout, result.stderr
    models = providers.models()
    assert set(models) == {"copilot/grok-4.7", "or/maker/new:free", "or/luna", "auto"}
    assert models["copilot/grok-4.7"]["model_info"] == {"mode": "responses"}
    router = models["auto"]["litellm_params"]["complexity_router_config"]
    assert router["tiers"] == {"SIMPLE": ["or/maker/new:free"], "MEDIUM": ["or/luna"], "COMPLEX": ["or/luna"], "REASONING": ["copilot/grok-4.7"]}
    assert router["default_model"] == "or/luna"
    config = config_of(home)
    assert config["router_settings"]["fallbacks"] == [{"copilot/grok-4.7": ["or/luna"]}, {"or/maker/new:free": ["or/luna"]}]
    assert config["litellm_settings"] == {"max_budget": 5, "budget_duration": "7d"} and config["guardrails"]
    assert config["general_settings"]["master_key"] == "os.environ/LITELLM_MASTER_KEY"
    asked = {message: (choices, ticked) for _, message, choices, ticked in result.questions}
    offered, ticked = asked["OpenRouter models"]
    assert not ticked and "or/maker/no-tools" not in offered and "or/openai/gpt-6-luna" not in offered  # that is or/luna
    assert "or/ling-flash" not in str([asked[m] for m in asked if m.startswith("auto,")])  # only what was chosen


def test_setup_again_changes_nothing_by_itself(home, providers, setup):
    before = home.config.read_text()
    result = setup()
    assert result.returncode == 0 and "Nothing to change" in result.stdout, result.stdout + result.stderr
    assert home.config.read_text() == before


def test_lists_show_the_levels_a_model_is_in(setup):
    result = setup(answers={"SIMPLE": ["or/free"], "MEDIUM": ["or/free", "or/luna"]})
    shown = {line.split(" | ")[0]: line.split(" | ")[1:] for line in result.stdout.splitlines() if line.startswith("SHOWN")}
    shown = lambda question, shown=shown: next(names for q, names in shown.items() if question in q)
    assert "or/luna  (C R)" in shown("OpenRouter models") and "or/free" in shown("OpenRouter models")
    assert "or/luna  (C R)" in shown("SIMPLE") and "or/nemotron-ultra-free" in shown("SIMPLE")  # its own level is the tick
    assert "or/free  (S)" in shown("MEDIUM")  # just answered
    assert "or/luna  (M R)" in shown("COMPLEX") and "or/free  (S M)" in shown("COMPLEX")
    assert "or/luna  (M C R)" in shown("cannot decide")
    assert "S = SIMPLE, M = MEDIUM, C = COMPLEX, R = REASONING" in result.stdout


def test_setup_takes_out_what_is_not_offered_and_keeps_unknown_providers(home, providers, setup):
    home.config.write_text(home.config.read_text().replace("model_list:", "model_list:\n  - {model_name: mine, litellm_params: {model: other/mine}}"))
    providers.without("openrouter", "inclusionai/ling-3.1-flash")
    result = setup(answers={"Which providers": ["or", "copilot"]})
    assert "Not offered any more: or/ling-flash" in result.stdout
    models = providers.models()
    assert "mine" in models and "or/luna" in models and "or/ling-flash" not in models and "openai/luna" not in models
    assert models["auto"]["litellm_params"]["complexity_router_config"]["tiers"]["MEDIUM"] == ["or/deepseek-flash", "or/qwen3.6-35b"]


def test_provider_that_does_not_answer_keeps_yours(providers, setup):
    del providers.offers["openrouter"]
    result = setup()
    assert "or: no list of models" in result.stdout and "Nothing to change" in result.stdout


def test_setup_without_auto_limit_fallbacks_and_hiding(home, providers, setup):
    result = setup(answers={"Set up auto": False, "Keep what is tried": False, "When a model fails": False, "dollars": "0", "Hide keys": False})
    assert result.returncode == 0, result.stderr
    assert "auto" not in providers.models() and set(config_of(home)) == {"model_list", "general_settings"}
    result = home.command("on")
    assert result.returncode != 0 and "no auto" in result.stderr and not (home.root / "state/cli").exists()


def test_setup_asks_for_missing_keys(home, providers, setup):
    home.env_file.unlink()
    (home.root / ".env.example").write_text("# note\nOPENROUTER_API_KEY=\nLITELLM_MASTER_KEY=\n")
    home.config.unlink()
    result = setup(answers={**FIRST, "Which providers": ["or", "openai", "copilot"], "OpenRouter key": "my-key", "OpenAI key": "", "address": "postgresql://u:p@db/x"})
    assert result.returncode == 0, result.stderr
    lines = home.env_file.read_text().splitlines()
    assert lines[:2] == ["# note", "OPENROUTER_API_KEY=my-key"] and lines[2].startswith("LITELLM_MASTER_KEY=sk-")
    assert lines[3:] == ["DATABASE_URL=postgresql://u:p@db/x"] and home.env_file.stat().st_mode & 0o777 == 0o600
    assert "my-key" not in result.stdout and lines[2].partition("=")[2] not in result.stdout


@pytest.mark.parametrize("answers", [{"Save this": False}, {"dollars": "STOP"}, {"dollars": "lots"}, {"after": "soon"}])
def test_nothing_is_saved_unless_you_finish(home, providers, setup, answers):
    before = home.config.read_text()
    assert not setup(answers={"OpenRouter models": ["or/luna"], "SIMPLE": ["or/luna"], "MEDIUM": ["or/luna"], **answers}).restarted
    assert home.config.read_text() == before


def test_setup_starts_the_proxy_without_a_service(setup):
    assert "PROXY STARTED" in setup(NO_SERVICE="1", CURL_EXIT="7").stdout
    result = setup(NO_SERVICE="1")  # it runs already, in another terminal
    assert "PROXY STARTED" not in result.stdout and "still runs with the old config" in result.stdout


@pytest.mark.parametrize("keys, ticked, result", [
    ([" ", "\x1b[B", "\x1b[B", " ", "\r"], [], ["or/luna", "copilot/grok"]),  # Space ticks and stays, Enter confirms all
    (["grok", " ", "\r"], ["or/luna"], ["or/luna", "copilot/grok"]),  # search, and keep what was ticked
    ([" ", "\r"], ["or/luna", "or/free"], ["or/free"]),  # Space again takes the tick away
    (["\x1b[B", "\r"], [], ["or/free"]),  # nothing ticked: the highlighted line, as in LiteLLM
])
def test_keys_in_a_list(monkeypatch, keys, ticked, result):
    """With the real InquirerPy."""
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    monkeypatch.syspath_prepend(str(REPO / "wrapper"))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    from questions import tick
    monkeypatch.setattr("sys.stdin", type("Terminal", (), {"isatty": lambda self: True})())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        def press():
            for key in keys:
                time.sleep(0.4)
                pipe.send_text(key)
        threading.Thread(target=press, daemon=True).start()
        assert tick("Models", {name: name for name in ("or/luna", "or/free", "copilot/grok")}, ticked) == result


def test_setup_needs_a_terminal(home):
    for command in (("setup",), ("providers", "add", "groq")):
        result = home.command(*command)
        assert result.returncode != 0 and "needs a terminal" in result.stderr


def test_wrong_words_are_refused(home, providers):
    before = home.config.read_text()
    for args in (("config",), ("config", "typo"), ("models", "typo"), ("models", "add"),
                 ("models", "add", "or/typo"), ("models", "add", "typo"), ("models", "add", "or/maker/new:free", "or/luna"),
                 ("models", "add", "or/maker/new:free", "status"), ("models", "add", "groq/x"), ("providers", "typo")):
        result = providers.run(*args)
        assert result.returncode != 0 and result.stderr and "Traceback" not in result.stderr, args
    assert home.config.read_text() == before


def test_find(providers):
    output = providers.run("models", "find", "NEW").stdout
    assert output.split("\n")[:2] == ["or/maker/new:free", "deepinfra/new/Priced"]
    assert "copilot/grok-4.7  (in config.yaml)" in providers.run("models", "find").stdout
    assert providers.run("models", "find", "typo").returncode != 0


def test_add_keeps_your_layout(home, providers):
    home.config.write_text("# my note\n" + home.config.read_text())
    before = home.config.read_text()
    assert providers.run("models", "add", "or/maker/new:free", "or/new").returncode == 0
    after = home.config.read_text()
    assert set(before.splitlines()) <= set(after.splitlines()) and len(after.splitlines()) == len(before.splitlines()) + 2
    assert providers.models()["or/new"]["litellm_params"] == {"model": "openrouter/maker/new:free", "api_key": "os.environ/OPENROUTER_API_KEY"}
    assert "or/new\n" in providers.run("models").stdout


@pytest.mark.parametrize("text", ["model_list: []\n", "model_list: [{model_name: a, litellm_params: {model: x/a}}]\n",
                                  "model_list:\n- model_name: a\n  litellm_params: {model: x/a}\n"])
def test_add_to_other_layouts(home, providers, text):
    home.config.write_text(text)
    result = providers.run("models", "add", "copilot/grok-4.7")
    assert result.returncode == 0 and "copilot/grok-4.7" in providers.models(), result.output


def test_models_shows_what_each_is_used_for(home):
    lines = {line.split()[0]: " ".join(line.split()[1:]) for line in home.command("models").stdout.splitlines()}
    assert lines["or/luna"] == "auto: COMPLEX, REASONING; auto's default; if it fails: copilot/claude-haiku-5.5"
    assert lines["or/free"] == "if it fails: or/deepseek-flash" and lines["openai/luna"] == ""


def test_models_shows_missing_keys(home):
    home.env_file.write_text("LITELLM_MASTER_KEY=k\nOPENROUTER_API_KEY=k\n")
    output = home.command("models").stdout
    assert output.startswith("auto\n") and "needs OPENAI_API_KEY" in next(line for line in output.splitlines() if line.startswith("openai/luna ")) and "copilot/*" not in output


# ---------------------------------------------------------------- the other providers of LiteLLM

@pytest.fixture
def groq(home, providers):
    """Groq, with an address in .env so that the local server answers."""
    providers.offers["groq"] = [{"id": "new-model"}, {"id": "whisper-new"}, {"id": "other-model"}]
    providers.env["GROQ_API_BASE"] = providers.env["OPENAI_API_BASE"].replace("openai", "groq")
    return {"Groq key": "groq-secret", "Groq models": ["groq/new-model"]}


def test_add_a_provider(home, providers, setup, groq):
    home.config.write_text("# my note\n" + home.config.read_text())
    before, old = home.config.read_text(), providers.models()
    result = setup("providers", "add", "groq", answers=groq)
    assert result.returncode == 0, result.stderr
    assert "groq-secret" not in result.stdout + result.stderr and "GROQ_API_KEY=groq-secret" in home.env_file.read_text()
    assert set(before.splitlines()) <= set(home.config.read_text().splitlines())  # your layout, auto and the rest stay
    models = providers.models()
    assert models.pop("groq/new-model")["litellm_params"] == {"model": "groq/new-model", "api_key": "os.environ/GROQ_API_KEY"} and models == old
    offered = next(choices for _, message, choices, _ in result.questions if message == "Groq models")
    assert offered == ["groq/new-model", "groq/other-model"]  # no speech
    assert "groq/" in providers.run("providers").stdout and "groq/new-model" in providers.run("models").stdout
    assert "groq/other-model\n" in providers.run("models", "find", "groq").stdout

    # Again: only what is new, with the key you have
    result = setup("providers", "add", "Groq", answers={"Groq models": ["groq/other-model"]})
    assert ["groq/other-model"] in [q[2] for q in result.questions] and "groq/other-model" in providers.models()


def test_wrong_key(home, providers, setup, groq):
    providers.offers["groq"] = 401
    before = home.config.read_text()
    result = setup("providers", "add", "groq", answers=groq)
    assert result.returncode != 0 and "does not accept GROQ_API_KEY" in result.stdout and home.config.read_text() == before


def test_no_key(home, providers, setup):
    before = home.config.read_text(), home.env_file.read_text()
    result = setup("providers", "add", "groq")
    assert result.returncode != 0 and "needs a key" in result.stderr and before == (home.config.read_text(), home.env_file.read_text())


def test_without_a_list_litellm_knows_some_and_you_can_type_others(home, providers, setup, groq):
    providers.offers["groq"] = 404
    result = setup("providers", "add", "groq", answers={**groq, "Groq models": [], "Other Groq models": "my/model groq/second"})
    assert result.returncode == 0 and "may be out of date" in result.stdout, result.stderr
    assert {"groq/my/model", "groq/second"} <= set(providers.models())
    known = next(choices for _, message, choices, _ in result.questions if message == "Groq models")
    assert known and all(name.startswith("groq/") for name in known)
    assert providers.run("models", "add", "groq/third", "third").returncode == 0
    assert providers.models()["third"]["litellm_params"]["model"] == "groq/third"


def test_server_of_your_own_needs_no_key(home, providers, setup):
    providers.offers["v1"] = [{"id": "my-model"}]  # at <address>/v1/models
    address = providers.env["OPENAI_API_BASE"].removesuffix("/openai")
    result = setup("providers", "add", "ollama", answers={"Ollama: address": address, "Ollama models": ["ollama_chat/my-model"]})
    assert result.returncode == 0, result.stdout + result.stderr
    assert providers.models()["ollama_chat/my-model"]["litellm_params"] == {
        "model": "ollama_chat/my-model", "api_base": "os.environ/OLLAMA_CHAT_API_BASE"}
    assert f"OLLAMA_CHAT_API_BASE={address}" in home.env_file.read_text()


def test_unknown_and_unclear_providers(setup):
    assert "written in config.yaml by hand" in setup("providers", "add", "bedrock").stderr
    assert "can be: " in setup("providers", "add", "ai").stderr


def test_add_a_provider_in_setup(home, providers, setup, groq):
    keep = ["copilot", "or", "openai", "deepinfra"]
    result = setup(answers={**groq, "Which providers": [*keep, "more"], "Which others": ["groq"]})
    assert result.returncode == 0 and "groq/new-model" in providers.models(), result.stderr
    after = home.config.read_text()
    result = setup()  # now it is one of yours
    asked = {message: ticked for _, message, _, ticked in result.questions}
    assert "groq" in asked["Which providers do you want to use?"] and asked["Groq models"] == ["groq/new-model"]
    assert "Nothing to change" in result.stdout and home.config.read_text() == after
    providers.offers["groq"] = 401  # no answer: yours stay
    assert "Nothing to change" in setup().stdout
    setup(answers={"Which providers": keep})
    assert "groq/new-model" not in providers.models()


def test_setup_keeps_models_with_a_key_written_by_hand(home, setup):
    home.config.write_text(home.config.read_text().replace(
        "model_list:", "model_list:\n  - {model_name: mine, litellm_params: {model: groq/mine, api_key: os.environ/MY_KEY}}"))
    assert "Nothing to change" in setup().stdout
