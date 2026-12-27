"""The questions of `llm-model-switch setup`. What you have already is ticked or filled in, so it can be run again to
change something. The questions about auto follow LiteLLM's own wizard (`lite autoroute configure`)."""
import os
import re
import secrets
import sys

from discover import PROVIDERS, all_offers, has_key, in_config, prefix_of, read_config, remove
from switch_settings import CONFIG, ENV_FILE, EXAMPLE, ROOT, Problem, env_value

NAMES = {"copilot": "GitHub Copilot", "or": "OpenRouter", "openai": "OpenAI", "deepinfra": "DeepInfra"}
TIERS = {
    "SIMPLE": "greetings, small questions, looking up a fact",
    "MEDIUM": "everyday work: small edits, summaries, explanations",
    "COMPLEX": "work of several steps: real code, finding the cause of a problem",
    "REASONING": "hard decisions and long thinking",
}
LEGEND = "Letters after a model are the levels of auto it is in: " + ", ".join(f"{tier[0]} = {tier}" for tier in TIERS)


# ---------------------------------------------------------------- kinds of questions

def prompts():
    if not sys.stdin.isatty():
        raise Problem("setup asks questions, so it needs a terminal. Without one: llm-model-switch config example")
    try:
        from InquirerPy import inquirer
        return inquirer
    except ImportError:
        raise Problem(f"InquirerPy not found. Run: cd {ROOT} && uv sync")


def tick(message, choices, ticked=()):
    """A list with a search, to tick any number of. `choices` is {value: text}. Returns the ticked values.

    The keys are those of LiteLLM's own setup. Enter with nothing ticked takes the highlighted line, also as LiteLLM does."""
    from InquirerPy.base.control import Choice
    return prompts().fuzzy(
        message=message, instruction="(↑↓ to move, type to search, Space to tick, Enter to confirm)",
        choices=[Choice(value, name=text, enabled=value in ticked) for value, text in choices.items()],
        multiselect=True, marker="[x] ", marker_pl="[ ] ", max_height="70%", keybindings={"toggle": [{"key": "space"}]},
        transformer=lambda names: f"{len(names)} chosen").execute()


def router_of(config):
    entry = next((m for m in config["model_list"] if m["model_name"] == "auto"), None)
    return entry["litellm_params"]["complexity_router_config"] if entry else {}


def models_in(tiers, tier):
    models = (tiers or {}).get(tier) or []
    return [models] if isinstance(models, str) else models


def with_levels(names, tiers, but=""):
    """{name: name with the first letters of the levels of auto it is in}, e.g. or/luna  (C R)."""
    levels = {name: " ".join(tier[0] for tier in TIERS if tier != but and name in models_in(tiers, tier)) for name in names}
    return {name: f"{name}  ({letters})" if letters else name for name, letters in levels.items()}


def in_order(names, before):
    """What was there already keeps its place, and the rest follows."""
    return [n for n in before if n in names] + [n for n in names if n not in before]


def yes(message, default):
    return prompts().confirm(message=message, default=default).execute()


def text(message, default="", check=lambda value: True, wrong="", hidden=False):
    ask = prompts().secret if hidden else prompts().text
    return ask(message=message, default=default, validate=lambda value: bool(check(value.strip())), invalid_message=wrong).execute().strip()


# ---------------------------------------------------------------- .env

def set_env(name, value):
    """Fill in one setting in .env, and leave the rest as it is."""
    if ENV_FILE.exists():
        lines = ENV_FILE.read_text().splitlines()
    else:
        lines = (ROOT / ".env.example").read_text().splitlines()
    places = [n for n, line in enumerate(lines) if re.match(rf"\s*(export )?{name}=", line)]
    if places:
        lines[places[-1]] = f"{name}={value}"  # the last one counts
    else:
        lines.append(f"{name}={value}")
    new = ENV_FILE.with_name(f"{ENV_FILE.name}.{os.getpid()}")
    new.touch(mode=0o600)
    new.write_text("\n".join(lines) + "\n")
    new.replace(ENV_FILE)


def ask_key(message, name):
    value = text(f"{message} (empty: skip)", hidden=True, check=lambda v: re.fullmatch(r"[^\s'\"#]*", v),
                 wrong="Without spaces, quotes or #")
    if value:
        set_env(name, value)


def ask_providers(copilot_login):
    chosen = tick("Which providers do you want to use?", NAMES, [p for p in PROVIDERS if has_key(p)])
    for prefix in chosen:
        if not has_key(prefix):
            if prefix == "copilot":
                copilot_login()
            else:
                ask_key(f"Your {NAMES[prefix]} key", PROVIDERS[prefix][3])
    if not env_value("LITELLM_MASTER_KEY"):
        set_env("LITELLM_MASTER_KEY", f"sk-{secrets.token_urlsafe(32)}")
        print(f"Made a password for the proxy: LITELLM_MASTER_KEY in {ENV_FILE}")
    usable = [p for p in chosen if has_key(p)]
    if not usable:
        raise Problem("No provider with a key or login. Nothing was changed in config.yaml.")
    return usable


# ---------------------------------------------------------------- config.yaml

def ask_models(config, providers, fresh):
    """Leaves the chosen models in `config`. Returns their names, without copilot/*."""
    found = all_offers(providers)
    chosen, gone = [], []
    tiers = {} if fresh else router_of(config).get("tiers")
    if tiers:
        print(LEGEND)
    for prefix in providers:
        ours = [m for m in config["model_list"] if prefix_of(m) == prefix]
        if prefix in found:
            entries, names = found[prefix]
            gone += [m["model_name"] for m in ours if m["litellm_params"]["model"].partition("/")[2] not in names]
            ours = [m for m in ours if m["model_name"] not in gone]
            have = in_config({"model_list": ours}, found)
            entries = ours + [m for m in entries if m["litellm_params"]["model"] not in have]
        else:
            entries = ours  # no answer: only what is in config.yaml
        if not entries:
            continue
        options = {m["model_name"]: m for m in sorted(entries, key=lambda m: m["model_name"])}
        texts = {n: f"{n}  all Copilot models, also new ones" if n.endswith("/*") else text
                 for n, text in with_levels(options, tiers).items()}
        picked = tick(f"{NAMES[prefix]} models", texts, () if fresh else [m["model_name"] for m in ours])
        chosen += [options[name] for name in picked]
    if gone:
        print(f"Not offered any more: {', '.join(gone)}")
    before = [m["model_name"] for m in config["model_list"]]
    names = {m["model_name"] for m in chosen}
    remove(config, {m["model_name"] for m in config["model_list"] if prefix_of(m)} - names)
    others = [m for m in config["model_list"] if m["model_name"] not in names]  # auto, and providers unknown here
    models = {m["model_name"]: m for m in chosen + others}
    config["model_list"] = [models[name] for name in in_order(models, before)]
    return sorted(name for name in models if name != "auto" and not name.endswith("/*"))


def ask_auto(config, names, template):
    entry = next((m for m in config["model_list"] if m["model_name"] == "auto"), None)
    if not names or not yes("Set up auto, which picks a model for each request?", bool(entry)):
        config["model_list"] = [m for m in config["model_list"] if m is not entry]
        return
    if not entry:
        entry = template
        config["model_list"].append(entry)
    router = entry["litellm_params"]["complexity_router_config"]
    # Starts with the levels you had, so that each question also shows what is ticked in the next ones
    tiers = router["tiers"] = {tier: [n for n in models_in(router.get("tiers"), tier) if n in names] for tier in TIERS}
    print(LEGEND)
    for tier, meaning in TIERS.items():
        tiers[tier] = in_order(tick(f"auto, {tier}: {meaning}", with_levels(names, tiers, but=tier), tiers[tier]), tiers[tier])
    default = router.get("default_model")
    from InquirerPy.base.control import Choice
    router["default_model"] = prompts().select(
        message="auto, when it cannot decide", choices=[Choice(n, name=text) for n, text in with_levels(names, tiers).items()],
        default=default if default in names else router["tiers"]["MEDIUM"][0]).execute()


def ask_fallbacks(config, names):
    settings = config.setdefault("router_settings", {}) or {}
    config["router_settings"] = settings
    rules = settings.get("fallbacks") or []
    if len(names) > 1 and not (rules and yes(f"Keep what is tried when a model fails? You have this for {len(rules)} models", True)):
        backups = []
        if yes("When a model fails, try other models?", bool(rules)):
            backups = tick("Models to try instead", {n: n for n in names})
        rules = [{name: [b for b in backups if b != name]} for name in names if set(backups) - {name}]
    settings["fallbacks"] = rules
    if not rules:
        del settings["fallbacks"]
    if not settings:
        del config["router_settings"]


def ask_rest(config, template):
    litellm = config.setdefault("litellm_settings", {}) or {}
    config["litellm_settings"] = litellm
    limit = text("Most that all chats together can spend, in US dollars (0: no limit)", str(litellm.get("max_budget", 0)),
                 lambda v: re.fullmatch(r"\d{1,6}(\.\d{1,2})?", v), "A number, e.g. 20")
    if float(limit):
        litellm["max_budget"] = float(limit) if "." in limit else int(limit)
        litellm["budget_duration"] = text("Start counting again after", str(litellm.get("budget_duration", "30d")),
                                          lambda v: re.fullmatch(r"[1-9]\d{0,3}[hd]", v), "Hours or days, e.g. 24h or 30d")
        if not env_value("DATABASE_URL"):
            print("The limit only works with a PostgreSQL database, see the README")
            ask_key("Its address, postgresql://...", "DATABASE_URL")
    else:
        litellm.pop("max_budget", None)
        litellm.pop("budget_duration", None)
    if not litellm:
        del config["litellm_settings"]

    ours = template["guardrails"][0]
    guardrails = config.get("guardrails") or []
    has_ours = any(g.get("guardrail_name") == ours["guardrail_name"] for g in guardrails)
    if yes("Hide keys, passwords and personal data from the models?", has_ours):
        guardrails = guardrails if has_ours else [*guardrails, ours]
    else:
        guardrails = [g for g in guardrails if g.get("guardrail_name") != ours["guardrail_name"]]
    config["guardrails"] = guardrails
    if not guardrails:
        del config["guardrails"]
    config.setdefault("general_settings", {}).setdefault("master_key", "os.environ/LITELLM_MASTER_KEY")


def ask_all(copilot_login):
    """Ask everything. Returns the new config, or nothing when the user does not want to save it."""
    prompts()
    fresh = not CONFIG.exists()
    template = read_config(EXAMPLE)
    config = read_config(EXAMPLE if fresh else CONFIG)
    providers = ask_providers(copilot_login)
    names = ask_models(config, providers, fresh)
    ask_auto(config, names, next(m for m in template["model_list"] if m["model_name"] == "auto"))
    ask_fallbacks(config, names)
    ask_rest(config, template)

    auto = next((m for m in config["model_list"] if m["model_name"] == "auto"), None)
    print(f"\nModels:     {', '.join(m['model_name'] for m in config['model_list'])}")
    for tier, models in (auto["litellm_params"]["complexity_router_config"]["tiers"] if auto else {}).items():
        print(f"{tier + ':':<11} {', '.join(models)}")
    budget = config.get("litellm_settings") or {}
    print(f"Limit:      {budget['max_budget']} US dollars every {budget['budget_duration']}" if budget.get("max_budget") else "Limit:      none")
    print(f"Hide data:  {'yes' if config.get('guardrails') else 'no'}\n")
    return config if yes("Save this and start the proxy? Replies in progress are cut off", True) else None
