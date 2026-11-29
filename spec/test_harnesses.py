"""Each harness: permanent switch, status, and one-shot launches."""

import json
import tomllib

import pytest

from conftest import Home

# --- Claude Code -----------------------------------------------------------


def test_claude_switch_round_trip(home: Home):
    path = home.write_json(".claude/settings.json",
                           {"model": "opus", "env": {"KEEP": "1", "ANTHROPIC_API_KEY": "stale"}})
    assert home.ok("use", "cc", "go").strip() == f"claude: go ({path})"
    settings = json.loads(path.read_text())
    assert settings["model"] == "opus"
    assert settings["env"]["KEEP"] == "1"
    assert "ANTHROPIC_API_KEY" not in settings["env"]
    assert settings["env"]["ANTHROPIC_BASE_URL"] == "https://opencode.ai/inference/go/anthropic"
    assert settings["apiKeyHelper"] == "hbridge key opencode-go"
    assert home.status("claude").provider == "go"
    assert path.read_text().endswith("\n") and '\n  "model": "opus"' in path.read_text()

    home.ok("use", "claude", "anthropic")
    settings = json.loads(path.read_text())
    assert settings["env"] == {"KEEP": "1"}
    assert "apiKeyHelper" not in settings
    assert home.status("claude") .provider == "anthropic"


def test_claude_drops_empty_env(home: Home):
    path = home.write_json(".claude/settings.json", {"env": {"ANTHROPIC_BASE_URL": "x"}})
    home.ok("use", "claude", "anthropic")
    assert "env" not in json.loads(path.read_text())


def test_claude_keeps_foreign_api_key_helper(home: Home):
    path = home.write_json(".claude/settings.json", {"apiKeyHelper": "my-own-helper"})
    home.ok("use", "claude", "anthropic")
    assert json.loads(path.read_text())["apiKeyHelper"] == "my-own-helper"


def test_claude_unknown_base_url(home: Home):
    home.write_json(".claude/settings.json", {"env": {"ANTHROPIC_BASE_URL": "https://elsewhere.test"}})
    status = home.status("claude")
    assert status.provider is None and status.detail == "base URL https://elsewhere.test"


def test_claude_one_shot_injects_token(home: Home, go_key):
    launch = home.launch("claude", "go", "-p", "hi", env={"ANTHROPIC_API_KEY": "inherited"})
    assert launch["argv"][1:] == ["-p", "hi"]
    assert launch["env"]["ANTHROPIC_AUTH_TOKEN"] == go_key
    assert launch["env"]["ANTHROPIC_BASE_URL"] == "https://opencode.ai/inference/go/anthropic"
    assert launch["env"]["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"] == "1"
    assert "ANTHROPIC_API_KEY" in launch["unset"]


def test_claude_default_launch_follows_settings(home: Home, go_key):
    home.ok("use", "claude", "go")
    assert home.launch("claude")["env"]["ANTHROPIC_AUTH_TOKEN"] == go_key
    home.ok("use", "claude", "anthropic")
    launch = home.launch("claude", env={"ANTHROPIC_BASE_URL": "stray"})
    assert "ANTHROPIC_AUTH_TOKEN" not in launch["env"]
    assert "ANTHROPIC_BASE_URL" in launch["unset"]


def test_one_shot_without_key_fails(home: Home):
    assert "no key found" in home.fails("run", "--print", "claude", "openrouter")


# --- Codex -----------------------------------------------------------------

CODEX_CONFIG = '''# my comment
model = "gpt-5.4"
model_provider = "openai"
model_reasoning_effort = "high"
developer_instructions = """
[not a table]
model = "inside a string"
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


def codex(home: Home) -> dict:
    return tomllib.loads(home.path(".codex/config.toml").read_text())


def test_codex_switch_preserves_file_and_adds_missing_provider(home: Home):
    path = home.write(".codex/config.toml", CODEX_CONFIG)
    out = home.ok("use", "cx", "go")
    assert out.startswith(f"codex: go (deepseek-v4.1-flash via opencode_go, {path})")
    text = path.read_text()
    config = tomllib.loads(text)
    assert text.startswith("# my comment\n")
    assert config["model"] == "deepseek-v4.1-flash"
    assert config["model_provider"] == "opencode_go"
    assert config["model_reasoning_effort"] == "high"
    assert config["developer_instructions"] == '[not a table]\nmodel = "inside a string"\n'
    assert config["tui"]["theme"] == "dark"
    go = config["model_providers"]["opencode_go"]
    assert go == {"name": "OpenCode Go", "base_url": "https://opencode.ai/zen/go/v1",
                  "wire_api": "responses", "auth": {"command": "hbridge", "args": ["key", "opencode-go"]}}
    assert home.status("codex").provider == "go"

    home.ok("use", "codex", "openrouter")
    config = codex(home)
    # The user's own table is left alone.
    assert config["model_providers"]["openrouter"]["env_key"] == "OPENROUTER_API_KEY"
    assert "auth" not in config["model_providers"]["openrouter"]
    assert path.read_text().count("[model_providers.opencode_go]") == 1

    home.ok("use", "codex", "sub")
    config = codex(home)
    assert (config["model"], config["model_provider"]) == ("gpt-5.4", "openai")
    assert home.status("codex").detail == "gpt-5.4"


def test_codex_creates_config_when_missing(home: Home):
    home.ok("use", "codex", "go")
    assert codex(home)["model_provider"] == "opencode_go"


def test_codex_status_defaults_to_subscription(home: Home):
    status = home.status("codex")
    assert (status.provider, status.detail) == ("openai", "default model")


def test_codex_invalid_config_is_reported(home: Home):
    home.write(".codex/config.toml", "model = [broken\n")
    assert "invalid TOML" in home.ok("status", "codex")


def test_codex_one_shot_flags_precede_subcommand(home: Home, go_key):
    launch = home.launch("codex", "go", "exec", "hi", env={"OPENAI_API_KEY": "would-beat-the-login"})
    argv = launch["argv"][1:]
    assert argv[-2:] == ["exec", "hi"]
    assert argv[argv.index("-m") + 1] == "deepseek-v4.1-flash"
    assert "model_provider=opencode_go" in argv
    inline = next(a for a in argv if a.startswith("model_providers.opencode_go="))
    assert 'base_url = "https://opencode.ai/zen/go/v1"' in inline
    assert 'auth = { command = "hbridge", args = ["key", "opencode-go"] }' in inline
    assert "OPENAI_API_KEY" in launch["unset"]
    assert not home.path(".codex/config.toml").exists()


def test_codex_one_shot_uses_existing_provider_table(home: Home):
    home.write(".codex/config.toml", CODEX_CONFIG)
    argv = home.launch("codex", "or", env={"OPENROUTER_API_KEY": "k-123456"})["argv"][1:]
    assert argv == ["-c", "model_provider=openrouter", "-m", "deepseek/deepseek-v4.1-flash"]


def test_codex_default_launch_unsets_api_keys(home: Home):
    launch = home.launch("codex", "resume", env={"CODEX_API_KEY": "x"})
    assert launch["argv"][1:] == ["resume"]
    assert "CODEX_API_KEY" in launch["unset"]


CODEX_BUNDLED = {"models": [
    {"slug": "gpt-new", "display_name": "New", "visibility": "list", "priority": 1,
     "upgrade": None, "service_tiers": [{"id": "priority"}], "tool_mode": "code_mode_only"},
    {"slug": "gpt-old", "display_name": "Old", "visibility": "list", "priority": 2,
     "upgrade": {"model": "gpt-new"}, "service_tiers": [{"id": "priority"}],
     "default_service_tier": "priority", "tool_mode": None, "context_window": 272000},
    {"slug": "hidden", "display_name": "Hidden", "visibility": "hide", "priority": 3},
]}


@pytest.fixture
def codex_debug(home: Home):
    """A fake codex whose `debug models --bundled` prints CODEX_BUNDLED."""
    bundled = home.write_json("bundled.json", CODEX_BUNDLED)
    home.fake("codex", f'#!/bin/sh\n[ "$1 $2 $3" = "debug models --bundled" ] && cat {bundled}\nexit 0\n')


def test_codex_provider_models_become_the_picker_catalog(home: Home, codex_debug):
    path = home.write(".codex/config.toml", CODEX_CONFIG)
    home.ok("use", "codex", "go")
    assert codex(home)["model_catalog_json"] == "~/.codex/hbridge-models-go.json"
    models = home.read_json(".codex/hbridge-models-go.json")["models"]
    assert models[0]["slug"] == "deepseek-v4.1-flash"  # `model` first
    assert models[0]["display_name"] == "DeepSeek V4.1 Flash"
    assert [m["slug"] for m in models][1:3] == ["deepseek-v4-pro", "kimi-k3"]
    assert [m["priority"] for m in models] == list(range(1, len(models) + 1))
    assert all(m["visibility"] == "list" for m in models)
    # Shaped like the last listed bundled model, minus OpenAI-only fields.
    assert models[0]["context_window"] == 272000
    assert models[0]["upgrade"] is None and models[0]["service_tiers"] == []
    assert models[0]["default_service_tier"] is None
    assert models[0]["description"] == "via OpenCode Go"
    assert "additional_speed_tiers" not in models[0]  # only reset when present

    home.ok("use", "codex", "openrouter")
    assert codex(home)["model_catalog_json"] == "~/.codex/hbridge-models-openrouter.json"
    assert path.read_text().count("model_catalog_json") == 1

    home.ok("use", "codex", "sub")
    assert "model_catalog_json" not in codex(home)
    assert "# my comment" in path.read_text()


def test_codex_keeps_a_users_own_model_catalog(home: Home, codex_debug):
    home.write(".codex/config.toml", 'model_catalog_json = "/etc/mine.json"\n' + CODEX_CONFIG)
    home.ok("use", "codex", "openai")
    assert codex(home)["model_catalog_json"] == "/etc/mine.json"


def test_codex_switch_survives_a_codex_without_catalog_dump(home: Home):
    assert "model list not written" in home.ok("use", "codex", "go")
    config = codex(home)
    assert config["model_provider"] == "opencode_go" and "model_catalog_json" not in config


def test_codex_one_shot_passes_its_catalog(home: Home, go_key, codex_debug):
    argv = home.launch("codex", "go", "exec", "hi")["argv"][1:]
    assert 'model_catalog_json="~/.codex/hbridge-models-go.json"' in argv
    assert not home.path(".codex/config.toml").exists()


def test_codex_one_shot_subscription_restores_stock_catalog(home: Home, codex_debug):
    home.ok("use", "codex", "go")
    argv = home.launch("codex", "openai", "exec", "hi")["argv"][1:]
    assert 'model_catalog_json="~/.codex/hbridge-models-openai.json"' in argv
    assert home.read_json(".codex/hbridge-models-openai.json") == CODEX_BUNDLED


# --- OpenCode --------------------------------------------------------------


def test_opencode_switch_updates_config_and_recent(home: Home):
    config = home.write_json(".config/opencode/opencode.json", {"model": "openai/gpt-5.4", "mcp": {"x": {}}})
    home.write_json(".local/state/opencode/model.json",
                    {"recent": [{"providerID": "openai", "modelID": "gpt-5.4"}], "favorite": []})
    out = home.ok("use", "oc", "go")
    assert out.strip() == f"opencode: go (opencode-go/deepseek-v4.1-flash, {config})"
    data = json.loads(config.read_text())
    assert data == {"model": "opencode-go/deepseek-v4.1-flash", "mcp": {"x": {}},
                    "small_model": "opencode-go/glm-5.3-flash"}
    saved = home.read_json(".local/state/opencode/model.json")
    assert "model" not in saved  # Kilo-only key
    assert saved["favorite"] == []
    assert [item["providerID"] for item in saved["recent"]] == ["opencode-go", "openai"]
    assert saved["variant"] == {"opencode-go/deepseek-v4.1-flash": "default"}
    status = home.status("opencode")
    assert (status.provider, status.detail) == ("go", "opencode-go/deepseek-v4.1-flash")


def test_opencode_new_config_is_jsonc(home: Home):
    home.ok("use", "opencode", "go")
    assert home.read_json(".config/opencode/opencode.jsonc")["model"] == "opencode-go/deepseek-v4.1-flash"


OPENCODE_SERVICE_FAKE = """#!/bin/sh
echo "$*" >> "$(dirname "$0")/opencode.calls"
case "$*" in
  "service status") echo http://127.0.0.1:4096 ;;
  "api debug.location.list") echo '[{"directory": "/w/orca space"}, {"directory": "/w/b"}]' ;;
esac
"""


def test_opencode_switch_reloads_running_service(home: Home):
    home.fake("opencode", OPENCODE_SERVICE_FAKE)
    assert "reloaded 2 open folders in the running server" in home.ok("use", "opencode", "openrouter")
    calls = home.path("bin/opencode.calls").read_text().splitlines()
    assert "api POST /api/location/reload?location%5Bdirectory%5D=/w/orca%20space" in calls
    assert "api POST /api/location/reload?location%5Bdirectory%5D=/w/b" in calls


def test_opencode_switch_never_starts_a_service(home: Home):
    assert "reloaded" not in home.ok("use", "opencode", "go")


def test_opencode_status_prefers_config_over_recent(home: Home):
    home.write_json(".config/opencode/opencode.jsonc", {"model": "openrouter/minimax/minimax-m3"})
    home.write_json(".local/state/opencode/model.json",
                    {"recent": [{"providerID": "opencode-go", "modelID": "glm-5.3"}]})
    status = home.status("opencode")
    assert (status.provider, status.detail) == ("openrouter", "openrouter/minimax/minimax-m3")


def test_opencode_status_reads_2x_model_object(home: Home):
    home.write_json(".config/opencode/opencode.jsonc", {"model": {"providerID": "opencode-go", "model": "kimi-k3"}})
    status = home.status("opencode")
    assert (status.provider, status.detail) == ("go", "opencode-go/kimi-k3")


def test_opencode_subscription_is_opencode_go(home: Home):
    assert home.ok("use", "opencode", "sub").startswith("opencode: go")
    assert "unknown provider 'openai'" in home.fails("use", "opencode", "openai")
    assert "has no login command" in home.fails("login", "opencode")


def test_opencode_one_shot_uses_inline_config(home: Home, go_key):
    launch = home.launch("opencode", "go", "run", "x", env={"OPENCODE_CONFIG_CONTENT": '{"theme": "x"}'})
    assert launch["argv"][1:] == ["run", "x"]  # 1.x: no --standalone
    assert json.loads(launch["env"]["OPENCODE_CONFIG_CONTENT"]) == {
        "theme": "x", "model": "opencode-go/deepseek-v4.1-flash", "small_model": "opencode-go/glm-5.3-flash"}
    assert launch["env"]["OPENCODE_API_KEY"] == go_key


def test_opencode_2x_one_shot_runs_standalone(home: Home, go_key):
    home.fake("opencode", "#!/bin/sh\necho '  --standalone   Run with a private server'\n")
    assert home.launch("opencode", "go", "run", "x")["argv"][1:] == ["--standalone", "run", "x"]


def test_opencode_configured_path_and_comments(home: Home):
    home.catalog.write_text(f'[settings]\nself = "hbridge"\n[tools.opencode]\nconfig = "{home.root}/oc/opencode.json"\n')
    home.write(".config/opencode/opencode.jsonc", '{\n  // keep me\n  "mcp": {}\n}\n')
    home.ok("use", "opencode", "go")
    assert home.read_json("oc/opencode.json")["model"] == "opencode-go/deepseek-v4.1-flash"
    assert "// keep me" in home.path(".config/opencode/opencode.jsonc").read_text()


# --- Kilo ------------------------------------------------------------------


def test_kilo_switch_updates_config_and_state(home: Home):
    config = home.write_json(".config/kilo/kilo.jsonc", {"model": "openai/gpt-5.4", "mcp": {"x": {}}})
    home.ok("use", "k", "go")
    data = json.loads(config.read_text())
    assert data["model"] == "opencode-go/deepseek-v4.1-flash"
    assert data["small_model"] == "opencode-go/glm-5.3-flash"
    assert data["mcp"] == {"x": {}}
    state = home.read_json(".local/state/kilo/model.json")
    assert state["model"]["code"] == {"providerID": "opencode-go", "modelID": "deepseek-v4.1-flash"}
    assert state["recent"][0]["providerID"] == "opencode-go"
    status = home.status("kilo")
    assert (status.provider, status.detail) == ("go", "opencode-go/deepseek-v4.1-flash")


def test_kilo_jsonc_comments_are_backed_up(home: Home):
    config = home.write(".config/kilo/kilo.jsonc",
                        '{\n  // keep me\n  "model": "openai/gpt-5.4", "url": "http://x//y", /* block */\n}\n')
    out = home.ok("use", "kilo", "openrouter")
    assert f"comments were dropped, original kept at {config}.bak" in out
    assert "// keep me" in home.path(".config/kilo/kilo.jsonc.bak").read_text()
    data = json.loads(config.read_text())
    assert data["url"] == "http://x//y"
    assert data["model"].startswith("openrouter/")


def test_kilo_status_recognises_other_models_by_prefix(home: Home):
    home.write_json(".local/state/kilo/model.json",
                    {"model": {"code": {"providerID": "opencode-go", "modelID": "glm-5.3"}}})
    status = home.status("kilo")
    assert (status.provider, status.detail) == ("go", "opencode-go/glm-5.3")


def test_kilo_one_shot(home: Home):
    home.write_json(".local/share/opencode/auth.json", {"openrouter": {"type": "api", "key": "or-key"}})
    launch = home.launch("kilo", "openrouter", "run", "x")
    assert launch["argv"][1:] == ["-m", "openrouter/deepseek/deepseek-v4.1-flash", "run", "x"]
    assert launch["env"]["OPENROUTER_API_KEY"] == "or-key"


# --- Pi --------------------------------------------------------------------


def test_pi_switch_and_one_shot(home: Home, go_key):
    path = home.write_json(".pi/agent/settings.json", {"theme": "dark"})
    home.ok("use", "pi", "go")
    assert json.loads(path.read_text()) == {
        "theme": "dark", "defaultProvider": "opencode-go", "defaultModel": "deepseek-v4.1-flash",
        "enabledModels": ["opencode-go/deepseek-v4.1-flash"]}
    assert home.status("pi").provider == "go"
    launch = home.launch("pi", "go")
    assert launch["argv"][1:] == [
        "--provider", "opencode-go", "--models", "opencode-go/deepseek-v4.1-flash",
        "--model", "deepseek-v4.1-flash", "--api-key", go_key]
    assert launch["env"]["OPENCODE_API_KEY"] == go_key


def test_pi_subscription_one_shot_drops_other_keys(home: Home):
    launch = home.launch("pi", "openai", env={"OPENROUTER_API_KEY": "x"})
    assert "--api-key" not in launch["argv"]
    assert "OPENROUTER_API_KEY" in launch["unset"]


def test_pi_default_launch_exports_available_keys(home: Home, go_key):
    launch = home.launch("pi")
    assert launch["argv"][1:] == []
    assert launch["env"]["OPENCODE_API_KEY"] == go_key


# --- Hermes ----------------------------------------------------------------


def test_hermes_uses_its_own_config_command(home: Home):
    env = {"OPENROUTER_API_KEY": "or-key"}
    assert home.ok("use", "h", "openrouter", env=env).strip() == (
        "hermes: openrouter (openrouter/deepseek/deepseek-v4.1-flash)")
    assert home.read_json(".hermes/fake.json") == {
        "model.provider": "openrouter", "model.default": "deepseek/deepseek-v4.1-flash"}
    assert home.status("hermes").provider == "openrouter"
    assert home.launch("hermes", "openrouter", "chat", env=env)["argv"][1:] == [
        "--provider", "openrouter", "-m", "deepseek/deepseek-v4.1-flash", "chat"]


def test_hermes_failure_is_reported(home: Home):
    home.fake("hermes", "#!/bin/sh\necho 'bad key path' >&2\nexit 3\n")
    assert "hermes config set model.provider opencode-go failed: bad key path" in home.fails("use", "hermes", "go")


# --- GitHub Copilot --------------------------------------------------------


def test_copilot_switch_round_trip(home: Home):
    settings_path = home.write_json(".copilot/settings.json", {"theme": "auto"})
    home.ok("use", "cp", "go")
    assert json.loads(settings_path.read_text()) == {"theme": "auto", "model": "opencode-go/deepseek-v4.1-flash"}
    registry = home.read_json(".copilot/providers.json")
    assert registry["providers"] == [{
        "name": "opencode-go", "type": "openai", "baseUrl": "https://opencode.ai/zen/go/v1",
        "wireApi": "completions", "apiKeyCommand": "hbridge key opencode-go"}]
    assert registry["models"] == [{"id": "deepseek-v4.1-flash", "provider": "opencode-go"}]
    status = home.status("copilot")
    assert (status.provider, status.detail) == ("go", "opencode-go/deepseek-v4.1-flash")

    home.ok("use", "copilot", "sub")
    assert json.loads(settings_path.read_text())["model"] == "auto"
    assert home.read_json(".copilot/providers.json") == registry  # BYOK entries stay
    status = home.status("copilot")
    assert (status.provider, status.detail) == ("github", "auto")


def test_copilot_keeps_existing_provider_entry(home: Home):
    mine = {"name": "openrouter", "type": "openai", "baseUrl": "https://example.test/v1", "apiKey": "x"}
    home.write_json(".copilot/providers.json", {"providers": [mine], "models": []})
    home.ok("use", "copilot", "openrouter")
    registry = home.read_json(".copilot/providers.json")
    assert registry["providers"] == [mine]
    assert registry["models"] == [{"id": "deepseek/deepseek-v4.1-flash", "provider": "openrouter"}]


def test_copilot_one_shot_leaves_config_alone(home: Home):
    env = {"OPENROUTER_API_KEY": "or-key", "COPILOT_PROVIDER_BASE_URL": "https://stale.test"}
    launch = home.launch("copilot", "openrouter", "-p", "hi", env=env)
    assert launch["argv"][1:] == ["--model", "openrouter/deepseek/deepseek-v4.1-flash", "-p", "hi"]
    assert "COPILOT_PROVIDER_BASE_URL" in launch["unset"]
    assert not home.path(".copilot/providers.json").exists()
    registry = json.loads(open(launch["env"]["COPILOT_PROVIDERS_CONFIG"]).read())
    assert registry["providers"][0]["apiKeyCommand"] == "hbridge key openrouter"

    sub = home.launch("copilot", "github")
    assert sub["argv"][1:] == ["--model", "auto"]
    assert "COPILOT_PROVIDERS_CONFIG" not in sub["env"]


def test_copilot_hand_picked_hosted_model_counts_as_subscription(home: Home):
    home.write_json(".copilot/settings.json", {"model": "claude-sonnet-4.6"})
    status = home.status("copilot")
    assert (status.provider, status.detail) == ("github", "claude-sonnet-4.6")


def test_copilot_key_command_is_portable_across_homes(home: Home):
    home.catalog.write_text(f'[settings]\nself = "{home.root}/.nix-profile/bin/hbridge"\n')
    home.ok("use", "copilot", "go")
    registry = home.read_json(".copilot/providers.json")
    assert registry["providers"][0]["apiKeyCommand"] == "$HOME/.nix-profile/bin/hbridge key opencode-go"


# --- shared behaviour ------------------------------------------------------


def test_writes_go_through_symlinks(home: Home):
    real = home.write("dotfiles/settings.json", "{}")
    link = home.path(".claude/settings.json")
    link.symlink_to(real)
    home.ok("use", "claude", "openrouter")
    assert link.is_symlink()
    assert "openrouter.ai" in real.read_text()


def test_writes_keep_file_permissions(home: Home):
    path = home.write_json(".pi/agent/settings.json", {})
    path.chmod(0o600)
    home.ok("use", "pi", "go")
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_unconfigured_harnesses_say_so(home: Home):
    for tool in ("pi", "kilo", "hermes", "copilot", "opencode"):
        status = home.status(tool)
        assert (status.provider, status.detail) == (None, "not configured"), tool


def test_invalid_json_config_is_an_error(home: Home):
    home.write(".pi/agent/settings.json", "{oops")
    assert "invalid JSON" in home.fails("use", "pi", "go")
