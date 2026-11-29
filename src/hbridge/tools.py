"""One adapter per harness: where its config lives, how to switch it, how to launch it."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hbridge import HBridgeError, credentials
from hbridge.catalog import Catalog
from hbridge.files import (
    atomic_write,
    codex_lines,
    expand,
    get_top_level,
    jsonc_has_comments,
    parse_toml,
    read_json,
    remove_top_level,
    set_top_level,
    toml_table,
    toml_value,
    write_json,
)

SHIM_MARKER = "# hbridge-shim"
NOT_CONFIGURED = "not configured"


def _xdg(name: str, fallback: str) -> Path:
    return expand(os.environ.get(name) or fallback)


def is_shim(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return SHIM_MARKER.encode() in handle.read(512)
    except OSError:
        return False


def which(binary: str, env: dict[str, str]) -> str | None:
    """Find a binary on PATH, skipping hbridge's own wrapper shims."""
    if os.sep in binary:
        path = expand(binary)
        return str(path) if os.access(path, os.X_OK) else None
    for directory in (env.get("PATH") or os.defpath).split(os.pathsep):
        candidate = Path(directory or ".") / binary
        if candidate.is_file() and os.access(candidate, os.X_OK) and not is_shim(candidate):
            return str(candidate)
    return None


def self_command(catalog: Catalog) -> list[str]:
    """How config files should invoke hbridge (for `hbridge key ...`)."""
    configured = catalog.settings.get("self")
    if configured:
        return shlex.split(configured) if isinstance(configured, str) else list(configured)
    found = shutil.which("hbridge")
    if found and not is_shim(Path(found)):
        return [os.path.abspath(found)]
    return [sys.executable, "-m", "hbridge"]


@dataclass
class Launch:
    argv: list[str]
    env: dict[str, str]


@dataclass
class Status:
    provider: str | None  # catalog provider key, or None when unrecognised
    detail: str  # model or raw value, for display


class Tool:
    name = ""

    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.spec = catalog.tool(self.name)

    # -- subscription login -------------------------------------------------

    def login_argv(self) -> list[str] | None:
        """The harness's own subscription login command, if it has one."""
        args = self.spec.get("login")
        binary = which(self.spec.get("binary") or self.name, dict(os.environ))
        return [binary, *args] if args and binary else None

    def logged_in(self) -> bool | None:
        """True/False from the harness's login status command; None if unknown."""
        args = self.spec.get("login_status")
        binary = which(self.spec.get("binary") or self.name, dict(os.environ))
        if not args or not binary:
            return None
        try:
            result = subprocess.run(
                [binary, *args], capture_output=True, text=True, timeout=15,
                stdin=subprocess.DEVNULL, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        output = (result.stdout + result.stderr).strip()
        if output.startswith("{"):
            try:
                return bool(json.loads(output).get("loggedIn"))
            except ValueError:
                pass
        return result.returncode == 0 and "not logged in" not in output.lower()

    # -- configuration ------------------------------------------------------

    def default_config(self) -> Path:
        raise NotImplementedError

    def config_path(self) -> Path:
        configured = self.spec.get("config")
        return expand(configured) if configured else self.default_config()

    def files(self) -> list[tuple[str, Path]]:
        """The files this harness reads or hbridge writes, for display."""
        return [("config", self.config_path())]

    def provider_spec(self, provider: str) -> dict[str, Any]:
        return self.catalog.tool_providers(self.name)[provider]

    def resolve(self, name: str) -> str:
        return self.catalog.resolve_provider(self.name, name)

    def binary(self, env: dict[str, str]) -> str:
        binary = self.spec.get("binary") or self.name
        found = which(binary, env)
        if not found:
            raise HBridgeError(f"{self.name}: '{binary}' not found on PATH")
        return found

    # -- operations ---------------------------------------------------------

    def set(self, provider: str) -> str:
        """Persistently select a provider; return a one-line summary."""
        raise NotImplementedError

    def status(self) -> Status:
        raise NotImplementedError

    def launch_args(self, provider: str, env: dict[str, str]) -> list[str]:
        """Extra CLI arguments for a one-shot launch with `provider`."""
        return []

    def launch(
        self, provider: str | None, args: list[str], env: dict[str, str] | None = None
    ) -> Launch:
        """Build the argv/env to exec. provider=None keeps the configured one."""
        env = dict(os.environ if env is None else env)
        for key in self.spec.get("unset_env") or []:
            env.pop(key, None)

        if provider is None:
            current = self.status().provider
            if current:
                for key in self.provider_spec(current).get("unset_env") or []:
                    env.pop(key, None)
            # Export every key this tool can use, so switching models inside
            # the session (where the tool supports it) also works.
            for name, spec in self.catalog.tool_providers(self.name).items():
                self._export_keys(name, spec, env, required=False)
            self.prepare_default_env(current, env)
            return Launch([self.binary(env), *args], env)

        spec = self.provider_spec(provider)
        for key in spec.get("unset_env") or []:
            env.pop(key, None)
        self._export_keys(provider, spec, env, required=True)
        extra = self.launch_args(provider, env)
        return Launch([self.binary(env), *extra, *args], env)

    def prepare_default_env(self, current: str | None, env: dict[str, str]) -> None:
        """Hook for adapters whose default launch needs more than keys."""

    def _export_keys(
        self, provider: str, spec: dict[str, Any], env: dict[str, str], *, required: bool
    ) -> str | None:
        names = spec.get("key_env") or []
        credential = self.catalog.credential_for(self.name, provider)
        if not credential or not (names or required):
            return None
        if required:
            key = credentials.require(self.catalog, credential, env)
        else:
            key, _ = credentials.resolve(self.catalog, credential, env)
            if key is None:
                return None
        for name in names:
            env[name] = key
        return key

    def key(self, provider: str, env: dict[str, str]) -> str | None:
        credential = self.catalog.credential_for(self.name, provider)
        return credentials.require(self.catalog, credential, env) if credential else None

    def credential_command(self, provider: str) -> list[str] | None:
        credential = self.catalog.credential_for(self.name, provider)
        if not credential:
            return None
        return [*self_command(self.catalog), "key", credential]

    def match_status(self, field: str, value: Any, detail: str) -> Status:
        for name, spec in self.catalog.tool_providers(self.name).items():
            if spec.get(field) == value:
                return Status(name, detail)
        return Status(None, detail)


# ---------------------------------------------------------------------------
# Claude Code
# ---------------------------------------------------------------------------

CLAUDE_BASE_KEYS = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS",
)


class Claude(Tool):
    name = "claude"

    def default_config(self) -> Path:
        base = os.environ.get("CLAUDE_CONFIG_DIR")
        return (expand(base) if base else expand("~/.claude")) / "settings.json"

    def managed_keys(self) -> set[str]:
        keys = set(CLAUDE_BASE_KEYS)
        for spec in self.catalog.tool_providers(self.name).values():
            keys.update((spec.get("env") or {}).keys())
        keys.add(self.spec.get("token_env") or "ANTHROPIC_AUTH_TOKEN")
        return keys

    def set(self, provider: str) -> str:
        path = self.config_path()
        settings = read_json(path)
        env = {k: v for k, v in (settings.get("env") or {}).items() if k not in self.managed_keys()}
        env.update({k: str(v) for k, v in (self.provider_spec(provider).get("env") or {}).items()})
        if env:
            settings["env"] = env
        else:
            settings.pop("env", None)

        # Surfaces that launch their own Claude binary (the VS Code extension,
        # desktop apps) never see the shell wrapper's token; apiKeyHelper
        # hands them the same key. Only the command is stored, never the key.
        command = self.credential_command(provider)
        helper = settings.get("apiKeyHelper")
        if command:
            settings["apiKeyHelper"] = shlex.join(command)
        elif isinstance(helper, str) and "hbridge" in helper:
            settings.pop("apiKeyHelper", None)
        write_json(path, settings)
        return f"claude: {provider} ({path})"

    def status(self) -> Status:
        env = read_json(self.config_path()).get("env") or {}
        base_url = env.get("ANTHROPIC_BASE_URL", "")
        model = env.get("ANTHROPIC_DEFAULT_SONNET_MODEL") or env.get("ANTHROPIC_MODEL") or ""
        for name, spec in self.catalog.tool_providers(self.name).items():
            wanted = (spec.get("env") or {}).get("ANTHROPIC_BASE_URL", "")
            if wanted == base_url:
                return Status(name, model or "default models")
        return Status(None, f"base URL {base_url}")

    def launch(self, provider, args, env=None):
        env = dict(os.environ if env is None else env)
        # A stray exported override would silently beat settings.json.
        for key in self.managed_keys():
            env.pop(key, None)
        return super().launch(provider, args, env)

    def _token(self, provider: str, env: dict[str, str], *, required: bool) -> None:
        credential = self.catalog.credential_for(self.name, provider)
        if not credential:
            return
        if required:
            key = credentials.require(self.catalog, credential, env)
        else:
            key, _ = credentials.resolve(self.catalog, credential, env)
            if key is None:
                return
        env[self.spec.get("token_env") or "ANTHROPIC_AUTH_TOKEN"] = key

    def launch_args(self, provider, env):
        for key, value in (self.provider_spec(provider).get("env") or {}).items():
            env[key] = str(value)
        self._token(provider, env, required=True)
        return []

    def prepare_default_env(self, current, env):
        # settings.json already carries the base URL and models; add the token.
        if current:
            self._token(current, env, required=False)


# ---------------------------------------------------------------------------
# Codex
# ---------------------------------------------------------------------------


class Codex(Tool):
    name = "codex"

    # A provider's `models` list becomes a Codex model catalog file, which
    # `model_catalog_json` in config.toml points at. The ChatGPT desktop app's
    # model picker shows that catalog instead of OpenAI's own models, which
    # another provider cannot serve. Only files named like this are hbridge's.
    CATALOG_KEY = "model_catalog_json"
    CATALOG_PREFIX = "hbridge-models-"
    # Fields that tie a catalog entry to OpenAI's own service; reset on every
    # entry copied from the bundled template.
    CATALOG_RESET = {
        "upgrade": None,
        "availability_nux": None,
        "service_tiers": [],
        "additional_speed_tiers": [],
        "default_service_tier": None,
    }

    def default_config(self) -> Path:
        base = os.environ.get("CODEX_HOME")
        return (expand(base) if base else expand("~/.codex")) / "config.toml"

    def provider_table(self, provider: str) -> tuple[str, dict[str, Any] | None]:
        spec = self.provider_spec(provider)
        model_provider = spec.get("model_provider")
        if not isinstance(model_provider, str) or not isinstance(spec.get("model"), str):
            raise HBridgeError(f"codex: provider '{provider}' needs model and model_provider")
        table = spec.get("provider_table")
        if not table:
            return model_provider, None
        table = dict(table)
        command = self.credential_command(provider)
        if command and "auth" not in table and "env_key" not in table:
            table["auth"] = {"command": command[0], "args": command[1:]}
        return model_provider, table

    # -- model catalog ------------------------------------------------------

    def bundled_catalog(self) -> list[dict[str, Any]] | None:
        """The model catalog shipped with the installed Codex, or None."""
        binary = which(self.spec.get("binary") or self.name, dict(os.environ))
        if not binary:
            return None
        try:
            result = subprocess.run(
                [binary, "debug", "models", "--bundled"], capture_output=True, text=True,
                timeout=30, stdin=subprocess.DEVNULL, check=False,
            )
            models = json.loads(result.stdout)["models"]
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
            return None
        return models if isinstance(models, list) and models else None

    def catalog_entries(self, provider: str, bundled: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Catalog entries for the provider's `models`, shaped like the bundled ones.

        Codex's required entry fields change between releases, so each entry is
        a copy of a bundled one (`model_template`, default: the last model the
        picker lists, the oldest and most generic) with its identity replaced.
        """
        spec = self.provider_spec(provider)
        named: dict[str, str] = {}
        for item in spec.get("models", []):
            slug, name = (item, item) if isinstance(item, str) else (item["slug"], item.get("name", item["slug"]))
            named.setdefault(slug, name)
        default = spec["model"]
        wanted = [(default, named.get(default, default))]
        wanted += [(slug, name) for slug, name in named.items() if slug != default]
        by_slug = {m.get("slug"): m for m in bundled}
        template = by_slug.get(spec.get("model_template")) or next(
            (m for m in reversed(bundled) if m.get("visibility") == "list"), bundled[-1]
        )
        label = self.catalog.providers.get(provider, {}).get("label") or provider
        entries = []
        for priority, (slug, name) in enumerate(wanted, start=1):
            entry = json.loads(json.dumps(template))
            entry.update({k: v for k, v in self.CATALOG_RESET.items() if k in entry})
            entry.update(
                slug=slug, display_name=name, description=f"via {label}",
                priority=priority, visibility="list",
            )
            entries.append(entry)
        return entries

    def catalog_path(self, provider: str) -> Path:
        return self.config_path().parent / f"{self.CATALOG_PREFIX}{provider}.json"

    def write_catalog(self, provider: str, models: list[dict[str, Any]]) -> str:
        """Write a catalog file; return its path as config.toml should name it."""
        path = self.catalog_path(provider)
        atomic_write(path, json.dumps({"models": models}, indent=1) + "\n")
        home = expand("~")
        try:
            return "~/" + str(path.relative_to(home))  # the same on every machine
        except ValueError:
            return str(path)

    def is_hbridge_catalog(self, value: str | None) -> bool:
        return bool(value) and Path(value).name.startswith(self.CATALOG_PREFIX)

    # -- operations ---------------------------------------------------------

    def set(self, provider: str) -> str:
        path = self.config_path()
        spec = self.provider_spec(provider)
        model_provider, table = self.provider_table(provider)
        lines = codex_lines(path)
        values = {"model": spec["model"], "model_provider": model_provider}
        note = ""
        catalog = None
        if spec.get("models"):
            bundled = self.bundled_catalog()
            if bundled:
                catalog = self.write_catalog(provider, self.catalog_entries(provider, bundled))
            else:
                note = "; model list not written (codex debug models failed)"
        if catalog:
            values[self.CATALOG_KEY] = catalog
        elif self.is_hbridge_catalog(get_top_level(lines, self.CATALOG_KEY)):
            lines = remove_top_level(lines, [self.CATALOG_KEY])
        lines = set_top_level(lines, values)
        config = parse_toml(lines, path)
        if table and model_provider not in (config.get("model_providers") or {}):
            lines.append(toml_table(f"model_providers.{model_provider}", table))
        parse_toml(lines, path)
        atomic_write(path, "".join(lines))
        return f"codex: {provider} ({spec['model']} via {model_provider}, {path}){note}"

    def status(self) -> Status:
        path = self.config_path()
        config = parse_toml(codex_lines(path), path)
        model_provider = config.get("model_provider", "openai")
        return self.match_status("model_provider", model_provider, config.get("model", "default model"))

    def launch_args(self, provider, env):
        # -c and -m are global flags: they must precede any subcommand.
        spec = self.provider_spec(provider)
        model_provider, table = self.provider_table(provider)
        args = ["-c", f"model_provider={model_provider}", "-m", spec["model"]]
        path = self.config_path()
        lines = codex_lines(path)
        existing = parse_toml(lines, path).get("model_providers") or {}
        if table and model_provider not in existing:
            args[:0] = ["-c", f"model_providers.{model_provider}={toml_value(table)}"]
        # Keep the picker in step with a one-shot provider: its own list, or
        # the stock list when config.toml points at another provider's list.
        current = get_top_level(lines, self.CATALOG_KEY)
        if spec.get("models") or self.is_hbridge_catalog(current):
            bundled = self.bundled_catalog()
            if bundled:
                models = self.catalog_entries(provider, bundled) if spec.get("models") else bundled
                catalog = self.write_catalog(provider, models)
                args[:0] = ["-c", f"{self.CATALOG_KEY}={toml_value(catalog)}"]
        return args


# ---------------------------------------------------------------------------
# OpenCode and Kilo (a fork of OpenCode): same config and state layout
# ---------------------------------------------------------------------------


class OpenCode(Tool):
    name = "opencode"
    config_names = ("opencode.jsonc", "opencode.json", "config.json")
    # True when the TUI's state file outranks `model` in the config.
    state_wins = False

    def default_config(self) -> Path:
        directory = _xdg("XDG_CONFIG_HOME", "~/.config") / self.name
        for name in self.config_names:
            if (directory / name).exists():
                return directory / name
        return directory / self.config_names[0]

    def files(self) -> list[tuple[str, Path]]:
        return [*super().files(), ("model state", self.state_path())]

    def state_path(self) -> Path:
        configured = self.spec.get("state")
        if configured:
            return expand(configured)
        return _xdg("XDG_STATE_HOME", "~/.local/state") / self.name / "model.json"

    def models(self, provider: str) -> tuple[str, str]:
        spec = self.provider_spec(provider)
        model = spec.get("model")
        if not isinstance(model, str) or "/" not in model:
            raise HBridgeError(
                f"{self.name}: provider '{provider}' needs model = \"<provider>/<model>\""
            )
        return model, str(spec.get("small_model") or model)

    def set(self, provider: str) -> str:
        path = self.config_path()
        model, small_model = self.models(provider)
        note = ""
        if jsonc_has_comments(path):
            backup = path.with_name(path.name + ".bak")
            shutil.copy2(os.path.realpath(path), backup)
            note = f"; comments were dropped, original kept at {backup}"
        settings = read_json(path, jsonc=True)
        settings["model"] = model
        settings["small_model"] = small_model
        write_json(path, settings)

        state_path = self.state_path()
        provider_id, _, model_id = model.partition("/")
        state = read_json(state_path)
        self.update_state(state, provider_id, model_id)
        recent = [
            item
            for item in (state.get("recent") or [])
            if not (
                isinstance(item, dict)
                and item.get("providerID") == provider_id
                and item.get("modelID") == model_id
            )
        ]
        state["recent"] = [{"providerID": provider_id, "modelID": model_id}, *recent[:9]]
        variants = dict(state.get("variant") or {})
        variants[model] = variants.get(model, "default")
        state["variant"] = variants
        write_json(state_path, state)
        reloaded = self.reload_running(dict(os.environ))
        if reloaded:
            note += f"; reloaded {reloaded} open folder{'s' if reloaded != 1 else ''} in the running server"
        return f"{self.name}: {provider} ({model}, {path}{note})"

    def reload_running(self, env: dict[str, str]) -> int:
        """Make OpenCode 2.x's background service pick up the new model.

        The service loads config once per project folder and keeps it, so a
        folder that stays open (an Orca workspace, say) would keep the old
        model. Reload every folder it has loaded; never start a service.
        """
        try:
            binary = self.binary(env)
        except HBridgeError:
            return 0

        def call(*args: str) -> str | None:
            try:
                result = subprocess.run(
                    [binary, *args], capture_output=True, text=True, timeout=15,
                    stdin=subprocess.DEVNULL, env=env, check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                return None
            return result.stdout if result.returncode == 0 else None

        if not (call("service", "status") or "").strip().startswith("http"):
            return 0
        try:
            locations = json.loads(call("api", "debug.location.list") or "[]")
        except ValueError:
            return 0
        reloaded = 0
        for location in locations if isinstance(locations, list) else []:
            directory = location.get("directory") if isinstance(location, dict) else None
            if not isinstance(directory, str):
                continue
            query = urllib.parse.quote("location[directory]") + "=" + urllib.parse.quote(directory)
            if call("api", "POST", f"/api/location/reload?{query}") is not None:
                reloaded += 1
        return reloaded

    def update_state(self, state: dict[str, Any], provider_id: str, model_id: str) -> None:
        """Hook for forks that keep more than the recent list in the state file."""

    def state_model(self) -> str:
        return ""

    def config_model(self) -> str:
        model = read_json(self.config_path(), jsonc=True).get("model")
        # OpenCode 2.x writes {"providerID": ..., "model": ...}.
        if isinstance(model, dict) and model.get("providerID") and model.get("model"):
            return f"{model['providerID']}/{model['model']}"
        return model if isinstance(model, str) else ""

    def status(self) -> Status:
        config_model = self.config_model()
        state_model = self.state_model()
        model = (state_model or config_model) if self.state_wins else (config_model or state_model)
        if not model:
            return Status(None, NOT_CONFIGURED)
        providers = self.catalog.tool_providers(self.name)
        for name, spec in providers.items():
            if spec.get("model") == model:
                return Status(name, model)
        prefix = model.partition("/")[0]
        for name, spec in providers.items():
            if str(spec.get("model", "")).partition("/")[0] == prefix:
                return Status(name, model)
        return Status(None, model)

    def launch_args(self, provider, env):
        # OpenCode 2.x has no top-level --model, so the model goes in as
        # inline config (1.x reads it too), merged over any the caller set.
        model, small_model = self.models(provider)
        try:
            inline = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
        except ValueError:
            inline = {}
        if not isinstance(inline, dict):
            inline = {}
        inline.update(model=model, small_model=small_model)
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(inline)
        # 2.x sessions otherwise attach to a shared background service, which
        # never sees this process's keys or inline config.
        return ["--standalone"] if self.has_standalone(env) else []

    def has_standalone(self, env: dict[str, str]) -> bool:
        try:
            result = subprocess.run(
                [self.binary(env), "--help"], capture_output=True, text=True, timeout=15,
                stdin=subprocess.DEVNULL, env=env, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return "--standalone" in result.stdout + result.stderr


class Kilo(OpenCode):
    name = "kilo"
    config_names = ("kilo.jsonc", "kilo.json")
    # Kilo keeps the active model in its state file and prefers it over the
    # config, so both must move together.
    state_wins = True

    def update_state(self, state: dict[str, Any], provider_id: str, model_id: str) -> None:
        models = dict(state.get("model") or {})
        models["code"] = {"providerID": provider_id, "modelID": model_id}
        state["model"] = models

    def state_model(self) -> str:
        code = (read_json(self.state_path()).get("model") or {}).get("code") or {}
        if code.get("providerID") and code.get("modelID"):
            return f"{code['providerID']}/{code['modelID']}"
        return ""

    def launch_args(self, provider, env):
        return ["-m", self.models(provider)[0]]

    def reload_running(self, env: dict[str, str]) -> int:
        return 0


# ---------------------------------------------------------------------------
# Pi
# ---------------------------------------------------------------------------


class Pi(Tool):
    name = "pi"

    def default_config(self) -> Path:
        base = os.environ.get("PI_CODING_AGENT_DIR")
        return (expand(base) if base else expand("~/.pi/agent")) / "settings.json"

    def ids(self, provider: str) -> tuple[str, str]:
        spec = self.provider_spec(provider)
        target, model = spec.get("provider"), spec.get("model")
        if not isinstance(target, str) or not isinstance(model, str):
            raise HBridgeError(f"pi: provider '{provider}' needs provider and model")
        return target, model

    def set(self, provider: str) -> str:
        path = self.config_path()
        target, model = self.ids(provider)
        settings = read_json(path)
        settings["defaultProvider"] = target
        settings["defaultModel"] = model
        settings["enabledModels"] = [f"{target}/{model}"]
        write_json(path, settings)
        return f"pi: {provider} ({target}/{model}, {path})"

    def status(self) -> Status:
        settings = read_json(self.config_path())
        target = settings.get("defaultProvider")
        if not target:
            return Status(None, NOT_CONFIGURED)
        return self.match_status("provider", target, f"{target}/{settings.get('defaultModel')}")

    def launch_args(self, provider, env):
        target, model = self.ids(provider)
        # --models is required: --api-key needs an explicit model scope.
        args = ["--provider", target, "--models", f"{target}/{model}", "--model", model]
        if self.provider_spec(provider).get("api_key_flag"):
            key = self.key(provider, env)
            if key:
                args += ["--api-key", key]
        return args


# ---------------------------------------------------------------------------
# Hermes
# ---------------------------------------------------------------------------


class Hermes(Tool):
    name = "hermes"

    def default_config(self) -> Path:
        base = os.environ.get("HERMES_HOME")
        return (expand(base) if base else expand("~/.hermes")) / "config.yaml"

    def ids(self, provider: str) -> tuple[str, str]:
        spec = self.provider_spec(provider)
        target, model = spec.get("provider"), spec.get("model")
        if not isinstance(target, str) or not isinstance(model, str):
            raise HBridgeError(f"hermes: provider '{provider}' needs provider and model")
        return target, model

    def _hermes(self, *args: str) -> str:
        binary = self.binary(dict(os.environ))
        result = subprocess.run([binary, *args], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise HBridgeError(f"hermes {' '.join(args)} failed: {message}")
        return result.stdout.strip()

    def set(self, provider: str) -> str:
        # Hermes' own writer keeps plugins, skills and unrelated settings.
        target, model = self.ids(provider)
        self._hermes("config", "set", "model.provider", target)
        self._hermes("config", "set", "model.default", model)
        return f"hermes: {provider} ({target}/{model})"

    def status(self) -> Status:
        target = self._hermes("config", "get", "model.provider")
        model = self._hermes("config", "get", "model.default")
        if not target:
            return Status(None, NOT_CONFIGURED)
        return self.match_status("provider", target, f"{target}/{model}")

    def launch_args(self, provider, env):
        target, model = self.ids(provider)
        return ["--provider", target, "-m", model]


# ---------------------------------------------------------------------------
# GitHub Copilot CLI
# ---------------------------------------------------------------------------


class Copilot(Tool):
    """Copilot CLI: GitHub-hosted models plus BYOK providers in providers.json.

    Both kinds coexist, so the permanent switch only moves `model` in
    settings.json; a BYOK provider is added to providers.json (with an
    `apiKeyCommand`, never the key) when it is missing.
    """

    name = "copilot"

    def home(self) -> Path:
        base = os.environ.get("COPILOT_HOME")
        return expand(base) if base else expand("~/.copilot")

    def default_config(self) -> Path:
        return self.home() / "settings.json"

    def files(self) -> list[tuple[str, Path]]:
        return [*super().files(), ("BYOK providers", self.providers_path())]

    def providers_path(self) -> Path:
        configured = self.spec.get("providers_config") or os.environ.get("COPILOT_PROVIDERS_CONFIG")
        return expand(configured) if configured else self.home() / "providers.json"

    def entry(self, provider: str) -> dict[str, Any] | None:
        table = self.provider_spec(provider).get("provider_entry")
        if not table:
            return None
        entry = dict(table)
        if not isinstance(entry.get("name"), str) or not isinstance(entry.get("baseUrl"), str):
            raise HBridgeError(f"copilot: provider '{provider}' provider_entry needs name and baseUrl")
        command = self.credential_command(provider)
        if command and not {"apiKey", "apiKeyCommand", "bearerToken"} & entry.keys():
            entry["apiKeyCommand"] = self.shell_command(command)
        return entry

    @staticmethod
    def shell_command(command: list[str]) -> str:
        """Copilot runs apiKeyCommand through a shell: write a path under the
        home directory as $HOME/..., so a providers.json shared between
        machines with different home paths keeps working."""
        text = shlex.join(command)
        home = str(Path.home())
        first = command[0]
        if first.startswith(home + os.sep) and shlex.quote(first) == first:
            text = "$HOME" + text[len(home):]
        return text

    def model(self, provider: str) -> str:
        """The value `--model` and settings.json take: `<provider>/<id>` for BYOK."""
        model = self.provider_spec(provider).get("model")
        if not isinstance(model, str):
            raise HBridgeError(f"copilot: provider '{provider}' needs model")
        entry = self.entry(provider)
        return f"{entry['name']}/{model}" if entry else model

    def with_entry(self, registry: dict[str, Any], provider: str) -> dict[str, Any]:
        """Add the provider and model to a providers.json registry if missing."""
        entry = self.entry(provider)
        if not entry:
            return registry
        registry = dict(registry)
        providers = list(registry.get("providers") or [])
        if not any(isinstance(p, dict) and p.get("name") == entry["name"] for p in providers):
            providers.append(entry)
        models = list(registry.get("models") or [])
        model_id = self.provider_spec(provider)["model"]
        if not any(
            isinstance(m, dict) and m.get("provider") == entry["name"] and m.get("id") == model_id
            for m in models
        ):
            models.append({"id": model_id, "provider": entry["name"]})
        registry["providers"], registry["models"] = providers, models
        return registry

    def set(self, provider: str) -> str:
        model = self.model(provider)
        if self.entry(provider):
            path = self.providers_path()
            registry = read_json(path)
            updated = self.with_entry(registry, provider)
            if updated != registry:
                write_json(path, updated)
        path = self.config_path()
        settings = read_json(path)
        settings["model"] = model
        write_json(path, settings)
        return f"copilot: {provider} ({model}, {path})"

    def status(self) -> Status:
        model = read_json(self.config_path()).get("model")
        if not model:
            return Status(None, NOT_CONFIGURED)
        model = str(model)
        prefix = model.partition("/")[0]
        hosted = None
        for name, spec in self.catalog.tool_providers(self.name).items():
            entry = spec.get("provider_entry")
            if entry and entry.get("name") == prefix:
                return Status(name, model)
            if not entry and hosted is None:
                hosted = name
        # Anything that is not a BYOK provider's model is GitHub-hosted.
        return Status(hosted, model)

    def launch_args(self, provider, env):
        if self.entry(provider):
            # A one-shot never edits providers.json: run against a copy that
            # has the provider (it holds a key command, not the key).
            registry = self.with_entry(read_json(self.providers_path()), provider)
            path = _xdg("XDG_CACHE_HOME", "~/.cache") / "hbridge" / f"copilot-providers-{provider}.json"
            write_json(path, registry)
            env["COPILOT_PROVIDERS_CONFIG"] = str(path)
        return ["--model", self.model(provider)]


ADAPTERS: dict[str, type[Tool]] = {
    cls.name: cls for cls in (Claude, Codex, OpenCode, Kilo, Pi, Hermes, Copilot)
}

TOOL_ALIASES = {
    "cc": "claude",
    "claude-code": "claude",
    "cx": "codex",
    "oc": "opencode",
    "k": "kilo",
    "kilocode": "kilo",
    "h": "hermes",
    "cp": "copilot",
    "gh-copilot": "copilot",
    "github-copilot": "copilot",
}


def get(catalog: Catalog, name: str) -> Tool:
    name = TOOL_ALIASES.get(name, name)
    adapter = ADAPTERS.get(name)
    if adapter is None:
        known = ", ".join(sorted(ADAPTERS))
        raise HBridgeError(f"unknown tool '{name}' (supported: {known})")
    return adapter(catalog)


def configured(catalog: Catalog) -> list[str]:
    return [name for name in ADAPTERS if name in catalog.tools]
