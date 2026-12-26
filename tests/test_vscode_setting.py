"""How `claude vscode on|off` edits VS Code's settings.json, which may contain comments."""
import json

import pytest

KEY = "claudeCode.claudeProcessWrapper"


def switch(home, action):
    return home.command("claude", "vscode", action)


def ours(home):
    return str(home.root / "wrapper/llm-model-switch")


@pytest.mark.parametrize("text", [
    b'{\n    "a.b": true,\n    "c": "x, y"\n}\n',
    b"{\n}\n",
    b'{\r\n    "a": 1\r\n}\r\n',
], ids=["other settings", "empty", "Windows line endings"])
def test_on_then_off_restores_the_file(home, text):
    home.settings.write_bytes(text)
    switch(home, "on")
    on = home.settings.read_bytes()
    assert json.loads(on) == {**json.loads(text), KEY: ours(home)}
    assert b"\n" not in on.replace(b"\r\n" if b"\r\n" in text else b"\n", b"")  # no mixed line endings
    assert "Claude VS Code:  LiteLLM" in home.command("status").stdout
    switch(home, "off")
    assert home.settings.read_bytes() == text


def test_missing_file_is_created(home):
    home.settings.unlink()
    home.settings.parent.rmdir()
    switch(home, "on")
    assert json.loads(home.settings.read_text()) == {KEY: ours(home)}


def test_on_twice_adds_it_once(home):
    switch(home, "on")
    switch(home, "on")
    assert home.settings.read_text().count(KEY) == 1


def test_commented_setting_is_ignored(home):
    home.settings.write_text(f'{{\n  // "{KEY}": "/old"\n  "a": 1\n}}\n')
    switch(home, "on")
    text = home.settings.read_text()
    assert f'// "{KEY}": "/old"' in text and f'"{KEY}": "{ours(home)}",' in text


def test_off_when_it_is_the_last_setting(home):
    home.settings.write_text(f'{{\n  "a": 1,\n  "{KEY}": "{ours(home)}"\n}}\n')
    switch(home, "off")
    assert json.loads(home.settings.read_text()) == {"a": 1}


def test_another_wrapper(home):
    """`off` keeps it, `on` replaces it."""
    home.settings.write_text(f'{{ "{KEY}": "/other.sh" }}\n')
    assert switch(home, "off").returncode != 0
    assert json.loads(home.settings.read_text()) == {KEY: "/other.sh"}
    switch(home, "on")
    assert json.loads(home.settings.read_text()) == {KEY: ours(home)}


def test_unreadable_file_is_not_changed(home):
    home.settings.write_text("not json")
    assert switch(home, "on").returncode != 0
    assert home.settings.read_text() == "not json"
