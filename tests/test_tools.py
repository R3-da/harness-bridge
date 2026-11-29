import json
import tomllib

import pytest

from hbridge import HBridgeError, tools


# --- Claude Code -----------------------------------------------------------

def test_claude_switch_round_trip(home, catalog):
    path = home / ".claude/settings.json"
    path.write_text(json.dumps({"model": "opus", "env": {"KEEP": "1", "ANTHROPIC_API_KEY": "stale"}}))
    claude = tools.get(catalog, "cc")

    claude.set("go")
    settings = json.loads(path.read_text())
    assert settings["model"] == "opus"
    assert settings["env"]["KEEP"] == "1"
    assert "ANTHROPIC_API_KEY" not in settings["env"]
    assert settings["env"]["ANTHROPIC_BASE_URL"] == "https://opencode.ai/inference/go/anthropic"
    assert settings["apiKeyHelper"] == "hbridge key opencode-go"
    assert claude.status().provider == "go"

    claude.set("anthropic")
    settings = json.loads(path.read_text())
    assert settings["env"] == {"KEEP": "1"}
    assert "apiKeyHelper" not in settings
    assert claude.status().provider == "anthropic"


def test_claude_keeps_foreign_api_key_helper(home, catalog):
    path = home / ".claude/settings.json"
    path.write_text(json.dumps({"apiKeyHelper": "my-own-helper"}))
    tools.get(catalog, "claude").set("anthropic")
    assert json.loads(path.read_text())["apiKeyHelper"] == "my-own-helper"


def test_claude_one_shot_injects_token(home, catalog, go_key, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "inherited")
    launch = tools.get(catalog, "claude").launch("go", ["-p", "hi"])
    assert launch.argv[1:] == ["-p", "hi"]
    assert launch.env["ANTHROPIC_AUTH_TOKEN"] == go_key
    assert launch.env["ANTHROPIC_BASE_URL"].startswith("https://opencode.ai")
    assert "ANTHROPIC_API_KEY" not in launch.env


def test_claude_default_launch_follows_settings(home, catalog, go_key):
    claude = tools.get(catalog, "claude")
    claude.set("go")
    launch = claude.launch(None, [])
    assert launch.env["ANTHROPIC_AUTH_TOKEN"] == go_key
    claude.set("anthropic")
    assert "ANTHROPIC_AUTH_TOKEN" not in claude.launch(None, []).env


def test_one_shot_without_key_fails(home, catalog):
    with pytest.raises(HBridgeError, match="no key found"):
        tools.get(catalog, "claude").launch("openrouter", [])


# --- Codex -----------------------------------------------------------------

CODEX_CONFIG = '''# my comment
model = "gpt-5.4"
model_provider = "openai"
model_reasoning_effort = "high"
developer_instructions = """
[not a table]
"""
model = "dup-written-by-desktop-app"

[model_providers.openrouter]
name = "OpenRouter"
base_url = "https://openrouter.ai/api/v1"
wire_api = "responses"
env_key = "OPENROUTER_API_KEY"

[tui]
theme = "dark"
'''


def test_codex_switch_preserves_file_and_adds_missing_provider(home, catalog):
    path = home / ".codex/config.toml"
    path.write_text(CODEX_CONFIG)
    codex = tools.get(catalog, "cx")

    codex.set("go")
    text = path.read_text()
    config = tomllib.loads(text)
    assert "# my comment" in text
    assert config["model"] == "deepseek-v4.1-flash"
    assert config["model_provider"] == "opencode_go"
    assert config["model_reasoning_effort"] == "high"
    assert config["tui"]["theme"] == "dark"
    go = config["model_providers"]["opencode_go"]
    assert go["base_url"] == "https://opencode.ai/zen/go/v1"
    assert go["auth"] == {"command": "hbridge", "args": ["key", "opencode-go"]}
    assert codex.status().provider == "go"

    codex.set("openrouter")
    config = tomllib.loads(path.read_text())
    # The user's own table is left alone.
    assert config["model_providers"]["openrouter"]["env_key"] == "OPENROUTER_API_KEY"
    assert "auth" not in config["model_providers"]["openrouter"]
    assert path.read_text().count("[model_providers.opencode_go]") == 1

    codex.set(codex.resolve("sub"))
    config = tomllib.loads(path.read_text())
    assert (config["model"], config["model_provider"]) == ("gpt-5.4", "openai")


def test_codex_creates_config_when_missing(home, catalog):
    tools.get(catalog, "codex").set("go")
    config = tomllib.loads((home / ".codex/config.toml").read_text())
    assert config["model_provider"] == "opencode_go"


def test_codex_status_defaults_to_subscription(home, catalog):
    assert tools.get(catalog, "codex").status().provider == "openai"


def test_codex_one_shot_flags_precede_subcommand(home, catalog, go_key, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "would-beat-the-login")
    launch = tools.get(catalog, "codex").launch("go", ["exec", "hi"])
    argv = launch.argv[1:]
    assert argv[-2:] == ["exec", "hi"]
    assert argv[argv.index("-m") + 1] == "deepseek-v4.1-flash"
    assert "model_provider=opencode_go" in argv
    # The provider table is passed inline because config.toml lacks it.
    inline = next(a for a in argv if a.startswith("model_providers.opencode_go="))
    assert 'base_url = "https://opencode.ai/zen/go/v1"' in inline
    assert "OPENAI_API_KEY" not in launch.env
    # And the file was not touched.
    assert not (home / ".codex/config.toml").exists()


def test_codex_default_launch_unsets_api_keys(home, catalog, monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", "x")
    launch = tools.get(catalog, "codex").launch(None, ["resume"])
    assert launch.argv[1:] == ["resume"]
    assert "CODEX_API_KEY" not in launch.env


# --- OpenCode --------------------------------------------------------------

def test_opencode_switch_updates_config_and_recent(home, catalog):
    config = home / ".config/opencode/opencode.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"model": "openai/gpt-5.4", "mcp": {"x": {}}}')
    state = home / ".local/state/opencode/model.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"recent": [{"providerID": "openai", "modelID": "gpt-5.4"}], "favorite": []}))
    opencode = tools.get(catalog, "oc")

    message = opencode.set("go")
    assert str(config) in message
    data = json.loads(config.read_text())
    assert data["model"] == "opencode-go/deepseek-v4.1-flash"
    assert data["small_model"] == "opencode-go/glm-5.3-flash"
    assert data["mcp"] == {"x": {}}
    saved = json.loads(state.read_text())
    assert "model" not in saved  # Kilo-only key
    assert saved["favorite"] == []
    assert [item["providerID"] for item in saved["recent"]] == ["opencode-go", "openai"]
    status = opencode.status()
    assert (status.provider, status.detail) == ("go", "opencode-go/deepseek-v4.1-flash")


OPENCODE_SERVICE_FAKE = """#!/bin/sh
echo "$*" >> "$(dirname "$0")/opencode.calls"
case "$*" in
  "service status") echo http://127.0.0.1:4096 ;;
  "api debug.location.list") echo '[{"directory": "/w/orca space"}, {"directory": "/w/b"}]' ;;
esac
"""


def test_opencode_switch_reloads_running_service(home, catalog):
    binary = home / "bin" / "opencode"
    binary.write_text(OPENCODE_SERVICE_FAKE)
    message = tools.get(catalog, "opencode").set("openrouter")
    assert "reloaded 2 open folders in the running server" in message
    calls = (home / "bin" / "opencode.calls").read_text().splitlines()
    assert "api POST /api/location/reload?location%5Bdirectory%5D=/w/orca%20space" in calls
    assert "api POST /api/location/reload?location%5Bdirectory%5D=/w/b" in calls


def test_opencode_switch_never_starts_a_service(home, catalog):
    # The fake opencode prints nothing for `service status` (stopped / 1.x).
    message = tools.get(catalog, "opencode").set("go")
    assert "reloaded" not in message


def test_opencode_status_prefers_config_over_recent(home, catalog):
    config = home / ".config/opencode/opencode.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"model": "openrouter/minimax/minimax-m3"}')
    state = home / ".local/state/opencode/model.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"recent": [{"providerID": "opencode-go", "modelID": "glm-5.3"}]}))
    status = tools.get(catalog, "opencode").status()
    assert (status.provider, status.detail) == ("openrouter", "openrouter/minimax/minimax-m3")


def test_opencode_status_reads_2x_model_object(home, catalog):
    config = home / ".config/opencode/opencode.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"model": {"providerID": "opencode-go", "model": "kimi-k3"}}')
    status = tools.get(catalog, "opencode").status()
    assert (status.provider, status.detail) == ("go", "opencode-go/kimi-k3")


def test_opencode_subscription_is_opencode_go(home, catalog):
    opencode = tools.get(catalog, "opencode")
    assert catalog.resolve_provider("opencode", "sub") == "go"
    assert "openai" not in catalog.tool_providers("opencode")
    assert opencode.login_argv() is None


def test_opencode_one_shot_uses_inline_config(home, catalog, go_key, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"theme": "x"}')
    launch = tools.get(catalog, "opencode").launch("go", ["run", "x"])
    assert launch.argv[1:] == ["run", "x"]  # 1.x: no --standalone
    assert json.loads(launch.env["OPENCODE_CONFIG_CONTENT"]) == {
        "theme": "x",
        "model": "opencode-go/deepseek-v4.1-flash",
        "small_model": "opencode-go/glm-5.3-flash",
    }
    assert launch.env["OPENCODE_API_KEY"] == go_key


def test_opencode_2x_one_shot_runs_standalone(home, catalog, go_key):
    binary = home / "bin" / "opencode"
    binary.write_text("#!/bin/sh\necho '  --standalone   Run with a private server'\n")
    launch = tools.get(catalog, "opencode").launch("go", ["run", "x"])
    assert launch.argv[1:] == ["--standalone", "run", "x"]


# --- Kilo ------------------------------------------------------------------

def test_kilo_switch_updates_config_and_state(home, catalog):
    config = home / ".config/kilo/kilo.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"model": "openai/gpt-5.4", "mcp": {"x": {}}}')
    kilo = tools.get(catalog, "k")

    kilo.set("go")
    data = json.loads(config.read_text())
    assert data["model"] == "opencode-go/deepseek-v4.1-flash"
    assert data["small_model"] == "opencode-go/glm-5.3-flash"
    assert data["mcp"] == {"x": {}}
    state = json.loads((home / ".local/state/kilo/model.json").read_text())
    assert state["model"]["code"] == {"providerID": "opencode-go", "modelID": "deepseek-v4.1-flash"}
    assert state["recent"][0]["providerID"] == "opencode-go"
    status = kilo.status()
    assert (status.provider, status.detail) == ("go", "opencode-go/deepseek-v4.1-flash")


def test_kilo_jsonc_comments_are_backed_up(home, catalog):
    config = home / ".config/kilo/kilo.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{\n  // keep me\n  "model": "openai/gpt-5.4", "url": "http://x//y",\n}\n')
    message = tools.get(catalog, "kilo").set("openrouter")
    assert "comments were dropped" in message
    assert "// keep me" in (config.parent / "kilo.jsonc.bak").read_text()
    data = json.loads(config.read_text())
    assert data["url"] == "http://x//y"
    assert data["model"].startswith("openrouter/")


def test_kilo_status_recognises_other_models_by_prefix(home, catalog):
    state = home / ".local/state/kilo/model.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"model": {"code": {"providerID": "opencode-go", "modelID": "glm-5.3"}}}))
    status = tools.get(catalog, "kilo").status()
    assert (status.provider, status.detail) == ("go", "opencode-go/glm-5.3")


def test_kilo_one_shot(home, catalog, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    launch = tools.get(catalog, "kilo").launch("openrouter", ["run", "x"])
    assert launch.argv[1:] == ["-m", "openrouter/deepseek/deepseek-v4.1-flash", "run", "x"]
    assert launch.env["OPENROUTER_API_KEY"] == "or-key"


# --- Pi --------------------------------------------------------------------

def test_pi_switch_and_one_shot(home, catalog, go_key):
    path = home / ".pi/agent/settings.json"
    path.write_text(json.dumps({"theme": "dark"}))
    pi = tools.get(catalog, "pi")
    pi.set("go")
    settings = json.loads(path.read_text())
    assert settings == {
        "theme": "dark",
        "defaultProvider": "opencode-go",
        "defaultModel": "deepseek-v4.1-flash",
        "enabledModels": ["opencode-go/deepseek-v4.1-flash"],
    }
    assert pi.status().provider == "go"

    launch = pi.launch("go", [])
    assert launch.argv[1:] == [
        "--provider", "opencode-go", "--models", "opencode-go/deepseek-v4.1-flash",
        "--model", "deepseek-v4.1-flash", "--api-key", go_key,
    ]
    assert launch.env["OPENCODE_API_KEY"] == go_key


def test_pi_subscription_one_shot_drops_other_keys(home, catalog, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    launch = tools.get(catalog, "pi").launch("openai", [])
    assert "--api-key" not in launch.argv
    assert "OPENROUTER_API_KEY" not in launch.env


def test_pi_default_launch_exports_available_keys(home, catalog, go_key):
    launch = tools.get(catalog, "pi").launch(None, [])
    assert launch.argv[1:] == []
    assert launch.env["OPENCODE_API_KEY"] == go_key


# --- Hermes ----------------------------------------------------------------

def test_hermes_uses_its_own_config_command(home, catalog, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    hermes = tools.get(catalog, "h")
    hermes.set("openrouter")
    data = json.loads((home / ".hermes/fake.json").read_text())
    assert data == {"model.provider": "openrouter", "model.default": "deepseek/deepseek-v4.1-flash"}
    assert hermes.status().provider == "openrouter"
    launch = hermes.launch("openrouter", ["chat"])
    assert launch.argv[1:] == ["--provider", "openrouter", "-m", "deepseek/deepseek-v4.1-flash", "chat"]


# --- GitHub Copilot --------------------------------------------------------

def test_copilot_switch_round_trip(home, catalog):
    settings_path = home / ".copilot/settings.json"
    settings_path.write_text(json.dumps({"theme": "auto"}))
    copilot = tools.get(catalog, "cp")

    copilot.set("go")
    assert json.loads(settings_path.read_text()) == {
        "theme": "auto", "model": "opencode-go/deepseek-v4.1-flash",
    }
    registry = json.loads((home / ".copilot/providers.json").read_text())
    assert registry["providers"] == [{
        "name": "opencode-go", "type": "openai", "baseUrl": "https://opencode.ai/zen/go/v1",
        "wireApi": "completions", "apiKeyCommand": "hbridge key opencode-go",
    }]
    assert registry["models"] == [{"id": "deepseek-v4.1-flash", "provider": "opencode-go"}]
    assert copilot.status() == tools.Status("go", "opencode-go/deepseek-v4.1-flash")

    copilot.set(copilot.resolve("sub"))
    assert json.loads(settings_path.read_text())["model"] == "auto"
    # BYOK entries stay: GitHub-hosted and BYOK models coexist.
    assert json.loads((home / ".copilot/providers.json").read_text()) == registry
    assert copilot.status() == tools.Status("github", "auto")


def test_copilot_keeps_existing_provider_entry(home, catalog):
    path = home / ".copilot/providers.json"
    mine = {"name": "openrouter", "type": "openai", "baseUrl": "https://example.test/v1", "apiKey": "x"}
    path.write_text(json.dumps({"providers": [mine], "models": []}))
    tools.get(catalog, "copilot").set("openrouter")
    registry = json.loads(path.read_text())
    assert registry["providers"] == [mine]
    assert registry["models"] == [{"id": "deepseek/deepseek-v4.1-flash", "provider": "openrouter"}]


def test_copilot_one_shot_leaves_config_alone(home, catalog, monkeypatch):
    # The key is checked up front, though Copilot fetches it via apiKeyCommand.
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("COPILOT_PROVIDER_BASE_URL", "https://stale.test")
    launch = tools.get(catalog, "copilot").launch("openrouter", ["-p", "hi"])
    assert launch.argv[1:] == ["--model", "openrouter/deepseek/deepseek-v4.1-flash", "-p", "hi"]
    assert "COPILOT_PROVIDER_BASE_URL" not in launch.env
    assert not (home / ".copilot/providers.json").exists()
    registry = json.loads(open(launch.env["COPILOT_PROVIDERS_CONFIG"]).read())
    assert registry["providers"][0]["apiKeyCommand"] == "hbridge key openrouter"

    sub = tools.get(catalog, "copilot").launch("github", [])
    assert sub.argv[1:] == ["--model", "auto"]
    assert "COPILOT_PROVIDERS_CONFIG" not in sub.env


def test_copilot_hand_picked_hosted_model_counts_as_subscription(home, catalog):
    (home / ".copilot/settings.json").write_text(json.dumps({"model": "claude-sonnet-4.6"}))
    assert tools.get(catalog, "copilot").status() == tools.Status("github", "claude-sonnet-4.6")


def test_copilot_key_command_is_portable_across_homes(home, monkeypatch):
    (home / "catalog.toml").write_text(f'[settings]\nself = "{home}/.nix-profile/bin/hbridge"\n')
    from hbridge.catalog import Catalog
    monkeypatch.setenv("HOME", str(home))
    tools.get(Catalog.load(), "copilot").set("go")
    registry = json.loads((home / ".copilot/providers.json").read_text())
    assert registry["providers"][0]["apiKeyCommand"] == "$HOME/.nix-profile/bin/hbridge key opencode-go"


# --- shared behaviour ------------------------------------------------------

def test_writes_go_through_symlinks(home, catalog):
    repo = home / "dotfiles"
    repo.mkdir()
    real = repo / "settings.json"
    real.write_text("{}")
    link = home / ".claude/settings.json"
    link.symlink_to(real)
    tools.get(catalog, "claude").set("openrouter")
    assert link.is_symlink()
    assert "openrouter.ai" in real.read_text()


def test_binary_lookup_skips_shims(home, catalog):
    shim_dir = home / "shims"
    shim_dir.mkdir()
    shim = shim_dir / "codex"
    shim.write_text(f"#!/bin/sh\n{tools.SHIM_MARKER}\nexec hbridge run codex\n")
    shim.chmod(0o755)
    env = {"PATH": f"{shim_dir}:{home / 'bin'}"}
    assert tools.which("codex", env) == str(home / "bin/codex")


def test_unconfigured_harnesses_say_so(home, catalog):
    assert tools.get(catalog, "pi").status() == tools.Status(None, tools.NOT_CONFIGURED)
    assert tools.get(catalog, "kilo").status() == tools.Status(None, tools.NOT_CONFIGURED)
    assert tools.get(catalog, "hermes").status() == tools.Status(None, tools.NOT_CONFIGURED)
    assert tools.get(catalog, "copilot").status() == tools.Status(None, tools.NOT_CONFIGURED)


CODEX_BUNDLED = {"models": [
    {"slug": "gpt-new", "display_name": "New", "visibility": "list", "priority": 1,
     "upgrade": None, "service_tiers": [{"id": "priority"}], "tool_mode": "code_mode_only"},
    {"slug": "gpt-old", "display_name": "Old", "visibility": "list", "priority": 2,
     "upgrade": {"model": "gpt-new"}, "service_tiers": [{"id": "priority"}],
     "default_service_tier": "priority", "tool_mode": None, "context_window": 272000},
    {"slug": "hidden", "display_name": "Hidden", "visibility": "hide", "priority": 3},
]}


@pytest.fixture
def codex_debug(home):
    """A fake codex whose `debug models --bundled` prints CODEX_BUNDLED."""
    bundled = home / "bundled.json"
    bundled.write_text(json.dumps(CODEX_BUNDLED))
    path = home / "bin/codex"
    path.write_text(f'#!/bin/sh\n[ "$1 $2 $3" = "debug models --bundled" ] && cat {bundled}\nexit 0\n')
    return bundled


def test_codex_provider_models_become_the_picker_catalog(home, catalog, codex_debug):
    path = home / ".codex/config.toml"
    path.write_text(CODEX_CONFIG)
    codex = tools.get(catalog, "codex")

    codex.set("go")
    config = tomllib.loads(path.read_text())
    assert config["model_catalog_json"] == "~/.codex/hbridge-models-go.json"
    models = json.loads((home / ".codex/hbridge-models-go.json").read_text())["models"]
    assert models[0]["slug"] == "deepseek-v4.1-flash"  # `model` first
    assert models[0]["display_name"] == "DeepSeek V4.1 Flash"
    assert [m["priority"] for m in models] == list(range(1, len(models) + 1))
    # Shaped like the last listed bundled model, minus OpenAI-only fields.
    assert models[0]["context_window"] == 272000
    assert models[0]["upgrade"] is None and models[0]["service_tiers"] == []
    assert models[0]["default_service_tier"] is None
    assert models[0]["description"] == "via OpenCode Go"

    codex.set("openrouter")
    config = tomllib.loads(path.read_text())
    assert config["model_catalog_json"] == "~/.codex/hbridge-models-openrouter.json"
    assert path.read_text().count("model_catalog_json") == 1

    codex.set(codex.resolve("sub"))
    assert "model_catalog_json" not in tomllib.loads(path.read_text())
    assert "# my comment" in path.read_text()


def test_codex_keeps_a_users_own_model_catalog(home, catalog, codex_debug):
    path = home / ".codex/config.toml"
    path.write_text('model_catalog_json = "/etc/mine.json"\n' + CODEX_CONFIG)
    tools.get(catalog, "codex").set("openai")
    assert tomllib.loads(path.read_text())["model_catalog_json"] == "/etc/mine.json"


def test_codex_switch_survives_a_codex_without_catalog_dump(home, catalog):
    summary = tools.get(catalog, "codex").set("go")
    assert "model list not written" in summary
    config = tomllib.loads((home / ".codex/config.toml").read_text())
    assert config["model_provider"] == "opencode_go"
    assert "model_catalog_json" not in config


def test_codex_one_shot_passes_its_catalog(home, catalog, go_key, codex_debug):
    argv = tools.get(catalog, "codex").launch("go", ["exec", "hi"]).argv[1:]
    assert 'model_catalog_json="~/.codex/hbridge-models-go.json"' in argv
    assert not (home / ".codex/config.toml").exists()


def test_codex_one_shot_subscription_restores_stock_catalog(home, catalog, codex_debug):
    codex = tools.get(catalog, "codex")
    codex.set("go")
    argv = codex.launch("openai", ["exec", "hi"]).argv[1:]
    assert 'model_catalog_json="~/.codex/hbridge-models-openai.json"' in argv
    stock = json.loads((home / ".codex/hbridge-models-openai.json").read_text())
    assert stock == CODEX_BUNDLED
