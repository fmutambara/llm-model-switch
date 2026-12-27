"""How `copilot vscode on|off` edits Copilot's model menu in VS Code (chatLanguageModels.json)."""
import json
import re

import pytest
from conftest import LOCAL, PUBLIC

OTHER = {"name": "Other", "vendor": "openai", "apiKey": "${input:other}"}
LITELLM = {"name": "LiteLLM", "vendor": "customendpoint", "apiKey": "${input:key}", "models": [
    {"id": "or/luna", "name": "My Luna", "url": "http://old", "vision": True},
    {"id": "or/gone", "name": "Gone", "url": "http://old"},
]}


@pytest.fixture
def menu(home):
    """A menu with LiteLLM set up, next to another provider."""
    home.menu.parent.mkdir()
    home.menu.write_text(json.dumps([OTHER, LITELLM]))
    return home


def models(home):
    return {m["id"]: m for m in home.menu_groups()["LiteLLM"]["models"]}


def switch(home, *args):
    return home.command("copilot", "vscode", *args)


def test_not_set_up_explains_and_changes_nothing(home):
    home.menu.parent.mkdir()
    home.menu.write_text(json.dumps([OTHER]))
    result = switch(home, "on")
    assert result.returncode != 0 and "Custom Endpoint" in result.output
    assert json.loads(home.menu.read_text()) == [OTHER]


def test_on_matches_config(menu):
    switch(menu, "on")
    assert set(models(menu)) == set(re.findall(r"model_name: (\S+)", menu.config.read_text())) - {"copilot/*"}
    assert {m["url"] for m in models(menu).values()} == {f"{PUBLIC}/v1/chat/completions"}


def test_on_keeps_your_names_options_and_key(menu):
    switch(menu, "on")
    assert models(menu)["or/luna"]["name"] == "My Luna" and models(menu)["or/luna"]["vision"] is True
    assert menu.menu_groups()["LiteLLM"]["apiKey"] == "${input:key}"
    assert menu.menu_groups()["Other"] == OTHER


def test_on_twice(menu):
    switch(menu, "on")
    assert "already on" in switch(menu, "on").output


def test_follows_compact_and_tunnel(menu):
    switch(menu, "on")
    menu.command("compact", "100000")
    assert {m["maxInputTokens"] for m in models(menu).values()} == {100000}
    menu.command("tunnel", "off")
    assert {m["url"] for m in models(menu).values()} == {f"{LOCAL}/v1/chat/completions"}
    menu.command("tunnel", "on")
    assert {m["url"] for m in models(menu).values()} == {f"{PUBLIC}/v1/chat/completions"}


def test_off_removes_only_litellm(menu):
    switch(menu, "off")
    assert json.loads(menu.menu.read_text()) == [OTHER]
    menu.command("tunnel", "off")  # must not bring it back
    assert json.loads(menu.menu.read_text()) == [OTHER]


def test_off_then_on_with_one_model(menu):
    switch(menu, "off")
    switch(menu, "on", "or/luna")
    assert menu.menu_groups()["LiteLLM"]["apiKey"] == "${input:key}"
    assert [m["name"] for m in models(menu).values()] == ["My Luna"]
    assert "LiteLLM models in the menu (or/luna)" in menu.command("status").stdout


def test_unreadable_file_is_not_changed(menu):
    menu.menu.write_text("not json")
    assert switch(menu, "on").returncode != 0
    assert menu.menu.read_text() == "not json"
