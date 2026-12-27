"""What the providers offer you now, and how to put it in config.yaml."""
import copy
import json
import os
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from providers import NO_ANSWER, catalogue, is_ready, known_models, load_litellm, provider_offers
from switch_settings import CONFIG, NO_CONFIG, ROOT, STATE, Problem, env_value

COPILOT_LOGIN = STATE / "github_copilot/access-token"  # written by LiteLLM, and also read by the proxy
# The start of a model's name in the menu: LiteLLM's name for the provider, where it lists its models, and the key for it.
# All others are in providers.py
PROVIDERS = {
    "copilot": ("github_copilot", "GITHUB_COPILOT_API_BASE", "https://api.githubcopilot.com", ""),
    "or": ("openrouter", "OPENROUTER_API_BASE", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "openai": ("openai", "OPENAI_API_BASE", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "deepinfra": ("deepinfra", "DEEPINFRA_API_BASE", "https://api.deepinfra.com/v1/openai", "DEEPINFRA_API_KEY"),
}


def load_yaml():
    try:
        import yaml
        return yaml
    except ImportError:
        raise Problem(f"PyYAML not found. Run: cd {ROOT} && uv sync")


def read_config(path=CONFIG):
    try:
        return load_yaml().safe_load(path.read_text())
    except FileNotFoundError:
        raise Problem(NO_CONFIG)


# ---------------------------------------------------------------- what the providers offer

def copilot_token():
    try:
        return COPILOT_LOGIN.read_text().strip()
    except OSError:
        return ""


def has_key(prefix):
    if prefix not in PROVIDERS:
        return is_ready(prefix)
    return bool(copilot_token() if prefix == "copilot" else env_value(PROVIDERS[prefix][3]))


def ask(prefix, key, **headers):
    _, setting, base, _ = PROVIDERS[prefix]
    request = urllib.request.Request(f"{os.environ.get(setting) or base}/models", headers={
        "Authorization": f"Bearer {key}", "User-Agent": "llm-model-switch", **headers})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.load(answer)["data"]


def copilot_offers():
    """The chat models that GitHub Copilot offers you now, as entries for model_list."""
    token = copilot_token()
    if not token:
        raise Problem("Copilot models are not listed: log in first with: llm-model-switch copilot login")
    try:
        models = ask("copilot", token, **{"Copilot-Integration-Id": "vscode-chat", "Editor-Version": "vscode/1.95.0"})
        return [copilot_entry(m) for m in sorted(models, key=lambda m: m["id"])
                if m.get("model_picker_enabled") and m["capabilities"]["type"] == "chat"
                and (m.get("policy") or {}).get("state", "enabled") == "enabled"]
    except NO_ANSWER as e:
        raise Problem(f"Copilot models are not listed: {e}") from e


def copilot_entry(model):
    entry = {"model_name": f"copilot/{model['id']}", "litellm_params": {"model": f"github_copilot/{model['id']}"}}
    apis = set(model.get("supported_endpoints") or [])
    if "/responses" in apis and not apis & {"/chat/completions", "/v1/messages"}:
        entry["model_info"] = {"mode": "responses"}  # LiteLLM's own list is sometimes wrong about this
    return entry


def other_offers(prefix):
    """The models of another provider that can chat and use tools, as entries for model_list.
    Also {name: the name it is listed under} for every name it accepts."""
    provider, _, _, key = PROVIDERS[prefix]
    try:
        models = ask(prefix, env_value(key))
        known = {} if prefix == "or" else known_models()
        entries, names = [], {m["id"].removeprefix(f"{provider}/"): m["id"].removeprefix(f"{provider}/") for m in models}
        for m in sorted(models, key=lambda m: m["id"]):
            name = m["id"].removeprefix(f"{provider}/")
            names.setdefault(m.get("canonical_slug") or name, name)  # OpenRouter also accepts the name with a date
            details, info = m.get("metadata") or {}, known.get(f"{provider}/{name}") or known.get(name)
            if prefix == "or":
                usable = "tools" in (m.get("supported_parameters") or ["tools"])
            elif info:
                usable = info.get("mode") in ("chat", "responses") and info.get("supports_function_calling")
            else:
                usable = "chat" in (details.get("tags") or [])
            if not usable or re.search(r"-\d{4}-\d\d-\d\d$", name):  # a dated copy of another model
                continue
            settings = {"model": f"{provider}/{name}", "api_key": f"os.environ/{key}"}
            price = details.get("pricing") or {}
            if not info:  # without a price, the budget does not count it
                for ours, theirs in (("input_cost_per_token", "input_tokens"), ("output_cost_per_token", "output_tokens"),
                                     ("cache_read_input_token_cost", "cache_read_tokens")):
                    if price.get(theirs) is not None:
                        settings[ours] = float(f"{price[theirs] / 1e6:.6g}")
            entries.append({"model_name": f"{prefix}/{name}", "litellm_params": settings})
        return entries, names
    except NO_ANSWER as e:
        raise Problem(f"{prefix}: no list of models: {e}") from e


def offers(prefix):
    if prefix not in PROVIDERS:
        return provider_offers(prefix)
    if prefix != "copilot":
        return other_offers(prefix)
    entries = copilot_offers()
    return entries, {name: name for name in ["*", *(m["litellm_params"]["model"].partition("/")[2] for m in entries)]}


def all_offers(prefixes):
    """{prefix: (entries, names)} of the providers that answered. Prints why the others did not."""
    prefixes = [p for p in prefixes if has_key(p)]
    if set(prefixes) - set(PROVIDERS):
        load_litellm()  # here, because it changes settings that the threads share
    found = {}
    with ThreadPoolExecutor() as pool:
        for prefix, answer in [(p, pool.submit(offers, p)) for p in prefixes]:
            try:
                found[prefix] = answer.result()
            except Problem as e:
                print(e)
    return found


# ---------------------------------------------------------------- config.yaml

def prefix_of(entry):
    provider = entry["litellm_params"]["model"].partition("/")[0]
    return next((p for p, (name, *_) in PROVIDERS.items() if name == provider), provider if provider in catalogue() else "")


def added_providers(config):
    """The providers in config.yaml that are not in PROVIDERS."""
    return sorted({prefix_of(m) for m in config.get("model_list") or []} - {"", *PROVIDERS})


def remove(config, gone):
    """Take models out of model_list, tiers and fallbacks."""
    config["model_list"] = [m for m in config["model_list"] if m["model_name"] not in gone]
    for m in config["model_list"]:
        tiers = (m["litellm_params"].get("complexity_router_config") or {}).get("tiers") or {}
        for tier, value in tiers.items():
            tiers[tier] = [n for n in (value if isinstance(value, list) else [value]) if n not in gone]
    settings = config.get("router_settings") or {}
    if settings.get("fallbacks"):
        rules = [{name: [b for b in backups if b not in gone]} for rule in settings["fallbacks"]
                 for name, backups in rule.items() if name not in gone]
        settings["fallbacks"] = [rule for rule in rules if all(rule.values())]


def in_config(config, found):
    """The models in config.yaml, by the name that the provider lists them under."""
    models = set()
    for m in config.get("model_list") or []:
        provider, _, name = m["litellm_params"]["model"].partition("/")
        prefix = prefix_of(m)
        models.add(f"{provider}/{found[prefix][1].get(name, name) if prefix in found else name}")
    return models


def with_models(entries):
    """config.yaml with more models, and its text. Keeps your comments and layout when it can."""
    config, text = read_config(), CONFIG.read_text()
    wanted = copy.deepcopy(config)
    wanted["model_list"] = [*entries, *(config.get("model_list") or [])]
    yaml = load_yaml()
    lines = as_text(entries).splitlines()
    match = re.search(r"^model_list:[ \t]*\n(?:[ \t]*(?:#.*)?\n)*?([ \t]*)- ", text, re.M)
    if match:
        start = text.index("\n", match.start()) + 1
        new = text[:start] + "".join(f"{match[1]}{line}\n" for line in lines) + text[start:]
        try:
            if yaml.safe_load(new) == wanted:
                return wanted, new
        except yaml.YAMLError:
            pass
    return wanted, as_text(wanted)


def as_text(data):
    return load_yaml().safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=200)


def save(text):
    """Write config.yaml in one step, so that a stop halfway cannot leave half a file."""
    new = CONFIG.with_name(f"config.yaml.{os.getpid()}")
    new.write_text(text)
    new.replace(CONFIG)
