"""The Copilot models in the menu come from Copilot itself. A small local server stands in for it."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import given


def offer(name, **changes):
    return {"id": name, "model_picker_enabled": True, "capabilities": {"type": "chat"}, **changes}


OFFERS = [offer("new-model"), offer("claude-haiku-5.5"), offer("allowed", policy={"state": "enabled"}),
          offer("needs-upgrade", policy={"state": "disabled"}), offer("internal", model_picker_enabled=False),
          offer("embedder", capabilities={"type": "embeddings"})]


@pytest.fixture
def copilot(home):
    """Runs a command while logged in to Copilot."""
    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/models" and self.headers["Authorization"] == "Bearer my-token"
            self.send_response(200 if ok else 401)
            self.end_headers()
            self.wfile.write(json.dumps({"data": OFFERS}).encode())

        def log_message(self, *args):
            pass

    login = home.root / "state/github_copilot/access-token"
    login.parent.mkdir(parents=True)
    login.write_text("my-token\n")
    server = HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield lambda *args: home.command(*args, GITHUB_COPILOT_API_BASE=f"http://127.0.0.1:{server.server_port}")
    server.shutdown()
    server.server_close()


def test_menu_shows_what_copilot_offers(copilot):
    menu = copilot().stdout
    assert ") copilot/new-model\n" in menu and ") copilot/allowed\n" in menu and ") or/luna\n" in menu
    assert menu.count("copilot/claude-haiku-5.5") == 1  # also in config.yaml
    for hidden in ("needs-upgrade", "internal", "embedder", "copilot/*"):
        assert hidden not in menu


def test_chat_on_an_offered_model(copilot):
    assert given(copilot("copilot/new-model"))["ANTHROPIC_MODEL"] == "copilot/new-model"


@pytest.mark.parametrize("name", ["copilot/typo", "copilot/needs-upgrade", "copilot/*"])
def test_other_copilot_models_are_refused(copilot, name):
    result = copilot(name)
    assert result.returncode != 0 and "Unknown model" in result.stderr


def test_not_logged_in(home):
    result = home.command()
    assert "log in to GitHub Copilot" in result.stderr and "or/luna" in result.stdout and "copilot/*" not in result.stdout
    assert "log in to GitHub Copilot" in home.command("copilot/new-model").stderr
    assert given(home.command("or/luna"))["ANTHROPIC_MODEL"] == "or/luna"


def test_copilot_does_not_answer(home, copilot):
    (home.root / "state/github_copilot/access-token").write_text("expired")
    result = copilot()
    assert "401" in result.stderr and "or/luna" in result.stdout and "expired" not in result.output
