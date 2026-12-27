# llm-model-switch

Run [Claude Code](https://claude.com/claude-code) and GitHub Copilot CLI on other models (OpenRouter, OpenAI, DeepInfra, GitHub Copilot)
through a local [LiteLLM](https://github.com/BerriAI/litellm) proxy. Plain `claude` keeps using your normal login.

## Setup

Needs Linux or WSL, Claude Code, [uv](https://docs.astral.sh/uv/) and `curl`.

```bash
git clone https://github.com/fmutambara/llm-model-switch.git ~/.config/llm-model-switch     # must be this folder
cd ~/.config/llm-model-switch
uv sync                                         # installs LiteLLM into .venv
cp .env.example .env && chmod 600 .env
mkdir -p ~/.local/bin && ln -s ~/.config/llm-model-switch/wrapper/llm-model-switch ~/.local/bin/
```

Fill in `.env`:

- `LITELLM_MASTER_KEY`: a password you make up, starting with `sk-`
- `OPENROUTER_API_KEY`: your [OpenRouter](https://openrouter.ai/) key, for `or/` models and `auto`
- `OPENAI_API_KEY` (optional): your [OpenAI](https://platform.openai.com/api-keys) key, for `openai/` models
- `DEEPINFRA_API_KEY` (optional): your [DeepInfra](https://deepinfra.com/dash/api_keys) key, for `deepinfra/` models

For `copilot/` models, log in once:

```bash
GITHUB_COPILOT_TOKEN_DIR=~/.config/llm-model-switch/state/github_copilot ~/.config/llm-model-switch/.venv/bin/python -c "from litellm.llms.github_copilot.authenticator import Authenticator; Authenticator().get_access_token()"
```

## Run

Start the proxy and leave it running:

```bash
~/.config/llm-model-switch/start-litellm-proxy.py
```

Then, in another terminal:

| Command | What it does |
|---|---|
| `llm-model-switch` | Pick a model from a menu |
| `llm-model-switch auto` | Let LiteLLM pick a model for each request |
| `llm-model-switch or/luna` | Use one model |
| `llm-model-switch or/luna -c` | Continue the last chat. Other Claude Code options work too |

The menu shows the models you have a key for. After adding a key, run `llm-model-switch reload`.

Models ending in `-free` cost nothing. Other `or/` models are billed to your OpenRouter account, and `auto` can
pick them. `openai/` and `deepinfra/` models are billed to your accounts there, and `auto` does not use them. See the prices
of [OpenAI](https://developers.openai.com/api/docs/pricing) and [DeepInfra](https://deepinfra.com/pricing).

## Switch on or off

Use LiteLLM for every new chat, without typing `llm-model-switch` each time:

| Command | What it does |
|---|---|
| `llm-model-switch on` / `off` | Everything below |
| `llm-model-switch claude on` / `off` | Claude Code, in the terminal and VS Code |
| `llm-model-switch claude cli on` / `off` | Only the `claude` command |
| `llm-model-switch claude vscode on` / `off` | Only Claude Code in VS Code |
| `llm-model-switch copilot on` / `off` | GitHub Copilot, in the terminal and VS Code |
| `llm-model-switch copilot cli on` / `off` | Only the `copilot` command ([Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli)) |
| `llm-model-switch copilot vscode on` / `off` | Only the LiteLLM models in Copilot Chat's model menu in VS Code |
| `llm-model-switch tunnel on` / `off` | Use your [tunnel](#remote-access-optional), or `localhost` |
| `llm-model-switch compact 120000` | Summarize long chats at this many tokens (this is the default) |
| `llm-model-switch status` | Show what is on |

`on` uses `auto`. Add a model to use just that one, e.g. `llm-model-switch claude cli on or/luna`. `off` goes back to
your normal login.

The first time, run `source ~/.bashrc` in terminals that are already open. After switching VS Code, reload its window.
On WSL, open the folder through the WSL extension.

Copilot in VS Code needs your key once: in Copilot Chat's model menu, open Manage Models, then Add Models > Custom
Endpoint. Name the group `LiteLLM` and enter your `LITELLM_MASTER_KEY`. `llm-model-switch copilot vscode on` then fills
in the models.

## Run in the background

To start the proxy automatically, create a systemd service once:

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/litellm.service <<'EOF'
[Service]
ExecStart=%h/.config/llm-model-switch/start-litellm-proxy.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now litellm
```

Logs: `journalctl --user -u litellm -f`

## Change models

Edit `litellm-config/config.yaml` (`tiers` controls what `auto` picks), then run:

```bash
llm-model-switch reload
```

It checks the file for mistakes, then restarts the proxy. Replies in progress are cut off. The proxy must run in the
[background](#run-in-the-background). If it doesn't, stop it and start it again yourself.

## Update LiteLLM

`uv.lock` fixes the version of every package. To move to the newest LiteLLM:

```bash
cd ~/.config/llm-model-switch
uv lock --upgrade-package litellm && uv sync
llm-model-switch reload
```

## Hide sensitive information

These are replaced with text like `[NAME_REDACTED]` before a request reaches a model, also in files and command output:

- API keys, tokens, private keys and passwords, found by [Betterleaks](https://github.com/betterleaks/betterleaks)
- Full names, street addresses and UK postcodes, found by [spaCy](https://spacy.io)
- Dates of birth, bank and card numbers, and ID numbers such as passport, NHS and US social security numbers

Email addresses, phone numbers and passwords without a digit are **not** hidden.

This happens on your computer, in `litellm-config/hide_sensitive_data.py`. To turn it off, remove `guardrails` from
`litellm-config/config.yaml`. It does not apply to chats with your normal login.

## Costs, budgets and dashboard (optional)

These need a PostgreSQL database. Put its address in `.env`, then run `llm-model-switch reload`:

```bash
DATABASE_URL=postgresql://user:password@host:5432/dbname
```

The dashboard is at <http://localhost:4000/ui>. Log in as `admin`, with your `LITELLM_MASTER_KEY` as the password.

With a database, all chats together can spend 20 US dollars every 30 days. To change that, edit `max_budget` in
`litellm-config/config.yaml` and reload.

To turn the database off, empty `DATABASE_URL` and reload.

## Remote access (optional)

To use the proxy from other machines through a Cloudflare Tunnel:

1. [Create a tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/create-local-tunnel/) to `http://localhost:4000`.
2. In its [configuration file](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/), set `path` to
   `^/v1/(chat/completions|messages)$` so that only the chat endpoints are public.
3. Set `LITELLM_PUBLIC_URL=https://llm.example.com` (your hostname) in `.env`.

Anyone with your `LITELLM_MASTER_KEY` can then use your models.

## Tests

```bash
uv run pytest
```

They run in a temporary home folder, so they need no key or running proxy and leave your settings alone.

## License

[MIT](LICENSE)

Not affiliated with or endorsed by BerriAI, Anthropic or GitHub.
