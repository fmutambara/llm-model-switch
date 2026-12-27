"""The providers that LiteLLM supports, from its own files: what each needs, and which models it has.

The four in discover.py have their own code. Of the others, only those that need no more than a key and an address are here:
Bedrock, Vertex AI and the like have a login of their own, and can be written in config.yaml by hand."""
import json
import logging
import os
import re
import urllib.error
import urllib.request
from functools import cache
from typing import NamedTuple

from switch_settings import VENV, Problem, env_value

NAMES = {"copilot": "GitHub Copilot", "or": "OpenRouter", "openai": "OpenAI", "deepinfra": "DeepInfra"}
NO_ANSWER = (OSError, ValueError, KeyError, TypeError, AttributeError)
# Servers of your own: a name, and the address they normally have. They can work without a key
LOCAL = {"ollama_chat": ("Ollama", "http://localhost:11434"), "lm_studio": ("LM Studio", "http://localhost:1234/v1"),
         "hosted_vllm": ("vLLM, or another server that works like OpenAI", "http://localhost:8000/v1"),
         "litellm_proxy": ("Another LiteLLM proxy", "")}
ELSEWHERE = {"github_copilot", "openrouter", "openai", "deepinfra",  # in discover.py
             "ollama",  # ollama_chat is the better one for chats
             "sagemaker"}  # needs an AWS login
NOT_CHAT = re.compile(r"embed|whisper|tts|rerank|guard|image|moderation|ocr|transcri|speech|diffusion", re.I)


class Provider(NamedTuple):
    name: str
    key: str  # the setting in .env
    address: str  # also a setting in .env
    needs_address: bool


def litellm_file(path):
    for file in VENV.glob(f"lib/python*/site-packages/litellm/{path}"):
        return json.loads(file.read_text())
    return {}


@cache
def known_models():
    """LiteLLM's own list, with what models can do and cost."""
    return litellm_file("model_prices_and_context_window_backup.json")


@cache
def catalogue():
    """{the start of its models' names: Provider}"""
    like_openai = litellm_file("llms/openai_like/providers.json")
    forms = {form["litellm_provider"]: form for form in litellm_file("proxy/public_endpoints/provider_create_fields.json")}
    with_chats = {m.get("litellm_provider") for m in known_models().values() if m.get("mode") in ("chat", "responses")}
    found = {}
    for prefix in {**forms, **like_openai}:
        form = forms.get(prefix) or {"provider_display_name": prefix.replace("_", " ").title(), "credential_fields": [{"key": "api_key"}]}
        fields = {field["key"]: field for field in form["credential_fields"]}
        simple = "api_key" in fields and not set(fields) - {"api_key", "api_base", "organization"}
        if simple and prefix not in ELSEWHERE and (prefix in LOCAL or prefix in like_openai or prefix in with_chats):
            setting = re.sub(r"\W", "_", prefix).upper()
            found[prefix] = Provider(LOCAL[prefix][0] if prefix in LOCAL else form["provider_display_name"],
                                     (like_openai.get(prefix) or {}).get("api_key_env") or f"{setting}_API_KEY", f"{setting}_API_BASE",
                                     prefix in LOCAL or bool(fields.get("api_base", {}).get("required")))
    return dict(sorted(found.items(), key=lambda item: item[1].name.lower()))


def name_of(prefix):
    return NAMES.get(prefix) or catalogue()[prefix].name


def is_ready(prefix):
    provider = catalogue()[prefix]
    return bool((prefix in LOCAL or env_value(provider.key)) and (not provider.needs_address or env_value(provider.address)))


@cache
def load_litellm():
    """Takes a few seconds, so only when it is needed."""
    settings = {"PYTHON_DOTENV_DISABLED": "1", "LITELLM_LOCAL_MODEL_COST_MAP": "True"}  # no .env, and nothing from the internet
    before = {name: os.environ.get(name) for name in settings}
    os.environ.update(settings)
    try:
        import litellm
        logging.getLogger("LiteLLM").setLevel(logging.CRITICAL)
        return litellm
    except ImportError:
        raise Problem("LiteLLM not found. Run: uv sync")
    finally:  # setup can start the proxy, which must not get these
        for name, value in before.items():
            os.environ.pop(name) if value is None else os.environ.update({name: value})


def usual_address(prefix):
    """The address that LiteLLM uses by itself, or an empty text when it does not tell."""
    if prefix in LOCAL:
        return LOCAL[prefix][1]
    try:
        return load_litellm().get_llm_provider(f"{prefix}/x", api_key="none")[3] or ""
    except Problem:
        raise
    except Exception:  # LiteLLM has many kinds
        return ""


def ask_address(prefix):
    """The names that the provider lists, or nothing when it has no list that works like OpenAI's."""
    provider = catalogue()[prefix]
    key, base = env_value(provider.key), (env_value(provider.address) or usual_address(prefix)).rstrip("/")
    headers = {"User-Agent": "llm-model-switch", **({"Authorization": f"Bearer {key}"} if key else {})}
    for url in [f"{base}/models", *([] if base.endswith("/v1") else [f"{base}/v1/models"])] if base else []:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as answer:
                models = json.load(answer)
            return [m["id"] for m in (models["data"] if isinstance(models, dict) else models)]
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise Problem(f"{provider.name} does not accept {provider.key} in .env. To change it: llm-model-switch providers add {prefix}")
        except urllib.error.URLError as e:
            if prefix in LOCAL:
                raise Problem(f"{provider.name} does not answer at {base}: {e.reason}")
            break
        except NO_ANSWER:
            pass
    return []


def live_names(prefix):
    names = ask_address(prefix)
    if not names and prefix not in LOCAL:  # LiteLLM can ask some others, e.g. Anthropic and Gemini
        from litellm.utils import bundled_provider_models, get_valid_models
        provider = catalogue()[prefix]
        names = get_valid_models(check_provider_endpoint=True, custom_llm_provider=prefix, api_key=env_value(provider.key),
                                 api_base=env_value(provider.address) or None)
        if set(names) == set(bundled_provider_models(prefix)):  # it did not ask
            names = []
    return [name.removeprefix(f"{prefix}/") for name in names]


def entry_for(prefix, name):
    provider = catalogue()[prefix]
    settings = {"model": f"{prefix}/{name}"}
    if env_value(provider.key) or prefix not in LOCAL:
        settings["api_key"] = f"os.environ/{provider.key}"
    if env_value(provider.address):
        settings["api_base"] = f"os.environ/{provider.address}"
    return {"model_name": f"{prefix}/{name}", "litellm_params": settings}


def provider_offers(prefix):
    """The models that can chat and use tools, as entries for model_list, and {name: name} of all that are listed now.
    The second is empty when the provider gave no list, and the models are those that LiteLLM knows."""
    load_litellm()
    live = live_names(prefix)
    known = {name.removeprefix(f"{prefix}/"): m for name, m in known_models().items()
             if m.get("litellm_provider") == prefix and prefix not in LOCAL}
    usable = [name for name in live or known if not re.search(r"-\d{4}-\d\d-\d\d$", name) and (
        known[name].get("mode") in ("chat", "responses") and known[name].get("supports_function_calling")
        if name in known else not NOT_CHAT.search(name))]
    return [entry_for(prefix, name) for name in sorted(set(usable))], {name: name for name in live}
