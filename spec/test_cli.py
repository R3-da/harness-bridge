"""Catalog, credentials, keys, shims and the general CLI."""

import json
import os
import subprocess
import sys

from conftest import Home, exe, hbridge_command

# --- catalog ---------------------------------------------------------------


def test_user_catalog_merges_on_defaults(home: Home):
    home.catalog.write_text('[tools.codex.providers.go]\nmodel = "glm-5.3"\n')
    data = json.loads(home.ok("catalog"))
    go = data["tools"]["codex"]["providers"]["go"]
    assert go["model"] == "glm-5.3"
    assert go["model_provider"] == "opencode_go"  # untouched default
    # Arrays replace, they are not merged.
    home.catalog.write_text('[credentials.openrouter]\nsources = [{ env = "MINE" }]\n')
    data = json.loads(home.ok("catalog"))
    assert data["credentials"]["openrouter"]["sources"] == [{"env": "MINE"}]


def test_catalog_reports_its_sources(home: Home):
    result = home.run("catalog", check=True)
    assert result.stderr.strip() == f"# sources: built-in, {home.catalog}"
    assert home.ok("catalog", "--path").strip() == str(home.catalog)


def test_catalog_flag_overrides_the_default_path(home: Home):
    other = home.write("other.toml", '[tools.codex.providers.go]\nmodel = "from-flag"\n')
    data = json.loads(home.ok("--catalog", str(other), "catalog"))
    assert data["tools"]["codex"]["providers"]["go"]["model"] == "from-flag"


def test_aliases_and_subscription(home: Home):
    assert home.ok("use", "claude", "sub").startswith("claude: anthropic")
    assert home.ok("use", "codex", "subscription").startswith("codex: openai")
    assert home.ok("use", "kilo", "or").startswith("kilo: openrouter")
    assert home.ok("use", "pi", "opencode-go").startswith("pi: go")
    assert "unknown provider 'anthropic'" in home.fails("use", "codex", "anthropic")


def test_tool_aliases(home: Home):
    for alias, name in [("cc", "claude"), ("cx", "codex"), ("oc", "opencode"), ("k", "kilo"),
                        ("h", "hermes"), ("cp", "copilot")]:
        assert home.ok("use", alias, "sub").startswith(f"{name}: ")
    assert "unknown tool 'nope'" in home.fails("use", "nope", "go")


def test_invalid_user_catalog(home: Home):
    home.catalog.write_text("not = [valid")
    assert "invalid TOML" in home.fails("status")


def test_includes_merge_before_own_keys(home: Home):
    home.write("models.toml",
               '[tools.codex.providers.go]\nmodel = "from-include"\n'
               '[tools.kilo.providers.go]\nmodel = "opencode-go/from-include"\n')
    home.catalog.write_text('include = ["models.toml", "~/absent.toml"]\n'
                            '[tools.kilo.providers.go]\nmodel = "opencode-go/own"\n')
    result = home.run("catalog", check=True)
    data = json.loads(result.stdout)
    assert data["tools"]["codex"]["providers"]["go"]["model"] == "from-include"
    assert data["tools"]["kilo"]["providers"]["go"]["model"] == "opencode-go/own"
    assert result.stderr.strip() == f"# sources: built-in, {home.path('models.toml')}, {home.catalog}"
    doctor = home.run("doctor").stdout
    assert f"included catalog not found: {home.path('absent.toml')}" in doctor


def test_include_cycle(home: Home):
    home.catalog.write_text('include = ["catalog.toml"]\n')
    assert "cycle" in home.fails("status")


def test_init_writes_a_starter_catalog_once(home: Home):
    home.catalog.unlink()
    assert home.ok("init").strip() == f"wrote {home.catalog}"
    assert "include = " in home.catalog.read_text()
    result = home.run("init")
    assert result.returncode == 1 and "already exists" in result.stdout
    assert home.ok("init", "--force").strip() == f"wrote {home.catalog}"


def test_providers_listing(home: Home):
    out = home.ok("providers", "codex")
    assert out.splitlines()[0] == "codex:"
    assert any(line.split()[:3] == ["openai", "gpt-5.4", "(subscription)"] for line in out.splitlines())
    assert "aliases: opencode-go, opencode" in out


# --- credentials -----------------------------------------------------------


def test_env_beats_opencode_auth(home: Home, go_key):
    assert home.ok("key", "opencode-go", env={"OPENCODE_GO_API_KEY": "from-env"}) == "from-env\n"


def test_opencode_auth_fallback(home: Home, go_key):
    assert home.ok("key", "opencode-go") == "go-secret\n"
    listing = home.ok("key", "list")
    assert "from opencode stored credential 'opencode-go'" in listing


def test_opencode_2x_account_json(home: Home):
    home.write_json(".local/share/opencode/account.json", {
        "version": 1,
        "accounts": {
            "old": {"credential": {"type": "api", "key": "stale"}},
            "new": {"credential": {"type": "api", "key": "go-2x"}},
        },
        "active": {"opencode-go": "new"},
    })
    assert home.ok("key", "opencode-go") == "go-2x\n"


def test_file_and_command_sources(home: Home):
    home.write("k", "file-key\n")
    home.catalog.write_text(f'''[credentials.openrouter]
sources = [{{ file = "{home.root}/missing" }}, {{ command = ["{sys.executable}", "-c", "print('cmd-key')"] }}]
[credentials.opencode-go]
sources = [{{ file = "{home.root}/k" }}, {{ command = "echo shell-key" }}]
''')
    assert home.ok("key", "openrouter") == "cmd-key\n"
    assert home.ok("key", "opencode-go") == "file-key\n"
    home.path("k").unlink()
    assert home.ok("key", "opencode-go") == "shell-key\n"


def test_missing_key_lists_sources(home: Home):
    err = home.fails("key", "openrouter")
    assert "no key found for credential 'openrouter'" in err
    assert "tried: hbridge (" in err and "; env OPENROUTER_API_KEY" in err


def test_unknown_credential(home: Home):
    assert "unknown credential 'nope'" in home.fails("key", "nope")


def test_key_set_list_remove(home: Home):
    out = home.ok("key", "set", "openrouter", input="or-saved-secret-1\n")
    assert "saved openrouter key in hbridge" in out and "or-saved-secret-1" not in out
    saved = home.path(".config/hbridge/keys/openrouter")
    assert oct(saved.stat().st_mode & 0o777) == "0o600"
    assert home.ok("key", "get", "openrouter", env={"OPENROUTER_API_KEY": "env-key-1234"}) == "or-saved-secret-1\n"
    listing = home.ok("key", "list")
    assert "openrouter" in listing and "from hbridge" in listing and "or-saved-secret-1" not in listing
    assert "removed openrouter key" in home.ok("key", "remove", "openrouter")
    assert home.ok("key", "openrouter", env={"OPENROUTER_API_KEY": "env-key-1234"}) == "env-key-1234\n"
    assert "no openrouter key saved" in home.ok("key", "remove", "openrouter")


def test_malformed_keys_are_rejected_without_echo(home: Home):
    for bad in ["short", "has space in it", 'quo"te-key-123', "back\\slash-key"]:
        err = home.fails("key", "set", "openrouter", input=bad + "\n")
        assert "doesn't look like an API key" in err
        assert bad not in err
    assert not home.path(".config/hbridge/keys/openrouter").exists()


# --- run -------------------------------------------------------------------


def test_run_parsing(home: Home):
    env = {"OPENROUTER_API_KEY": "k"}
    assert home.launch("kilo", "or", "--", "--help", env=env)["argv"][1:] == [
        "-m", "openrouter/deepseek/deepseek-v4.1-flash", "--help"]
    # A first argument that is not a provider belongs to the tool.
    assert home.launch("kilo", "run", "hello")["argv"][1:] == ["run", "hello"]
    assert home.launch("kilo", "default", "x")["argv"][1:] == ["x"]


def test_run_execs_the_harness(home: Home):
    home.fake("codex", '#!/bin/sh\necho "codex got: $*"\n')
    result = home.run("run", "codex", "default", "--", "resume", "--last")
    assert result.returncode == 0
    assert result.stdout == "codex got: resume --last\n"


def test_binary_lookup_skips_shims(home: Home):
    shim = exe(home.path("shims/codex"), "#!/bin/sh\n# hbridge-shim\nexec hbridge run codex\n")
    env = {"PATH": f"{shim.parent}{os.pathsep}{home.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"}
    assert home.launch("codex", env=env)["argv"][0] == str(home.bin / "codex")


def test_missing_harness_binary(home: Home):
    (home.bin / "codex").unlink()
    assert "codex: 'codex' not found on PATH" in home.fails("run", "--print", "codex")


# --- status / doctor -------------------------------------------------------


def test_use_and_status(home: Home):
    assert home.ok("use", "codex", "or").startswith("codex: openrouter")
    assert home.status("codex").provider == "openrouter"


def test_use_without_provider_prints_status(home: Home):
    assert "anthropic" in home.ok("use", "claude")
    assert "anthropic" in home.ok("use", "claude", "status")


def test_status_table(home: Home):
    (home.bin / "hermes").unlink()
    lines = home.ok("status").splitlines()
    assert [line.split()[0] for line in lines] == [
        "claude", "codex", "opencode", "kilo", "pi", "hermes", "copilot"]
    assert "hermes    -            not installed" in lines
    assert lines[0] == "claude    anthropic    default models"


def test_doctor_reports_missing_keys(home: Home):
    home.ok("use", "claude", "go")
    result = home.run("doctor")
    assert result.returncode == 1
    assert "missing  opencode-go" in result.stdout
    assert "problem  claude uses go" in result.stdout


def test_doctor_passes_when_keys_resolve(home: Home, go_key):
    home.ok("use", "claude", "go")
    result = home.run("doctor", env={"OPENROUTER_API_KEY": "or-key-123"})
    assert result.returncode == 0, result.stdout
    assert "ok       opencode-go (from opencode stored credential 'opencode-go')" in result.stdout


def test_version(home: Home):
    assert home.ok("--version").strip() == "hbridge 0.1.0"


# --- shims -----------------------------------------------------------------


def test_install_and_uninstall_shims(home: Home):
    target = home.path("shim-bin")
    out = home.ok("install-shims", "--dir", str(target), "--wrap")
    assert out.startswith(f"installed ") and f"commands in {target}:" in out
    names = {p.name for p in target.iterdir()}
    assert {"ccuse", "cxuse", "ocuse", "kuse", "piuse", "huse", "cpuse"} <= names
    assert {"claude-go", "claude-or", "claude-openrouter", "codex-openai", "kilo-go",
            "opencode-or", "pi-or"} <= names
    assert {"claude", "codex", "opencode"} <= names
    assert (target / "codex-go").read_text() == (
        '#!/bin/sh\n# hbridge-shim\nexec hbridge run codex go -- "$@"\n')
    assert (target / "ccuse").read_text() == '#!/bin/sh\n# hbridge-shim\nexec hbridge use claude "$@"\n'
    assert (target / "codex").read_text().endswith('exec hbridge run codex default -- "$@"\n')
    assert os.access(target / "ccuse", os.X_OK)
    assert f"note: {target} is not on PATH" in out

    (target / "mine").write_text("keep")
    assert home.ok("uninstall-shims", "--dir", str(target)).startswith("removed ")
    assert {p.name for p in target.iterdir()} == {"mine"}


def test_install_refuses_to_clobber_foreign_files(home: Home):
    target = home.path("shim-bin")
    target.mkdir()
    (target / "ccuse").write_text("someone else's script")
    assert "not written by hbridge" in home.fails("install-shims", "--dir", str(target))
    home.ok("install-shims", "--dir", str(target), "--force")
    assert "hbridge-shim" in (target / "ccuse").read_text()


def test_install_shims_with_explicit_command(home: Home):
    target = home.path("shim-bin")
    home.ok("install-shims", "--dir", str(target), "--command", "/opt/hbridge/bin/hbridge", "codex")
    assert {p.name for p in target.iterdir()} == {
        "cxuse", "codex-openai", "codex-go", "codex-openrouter", "codex-or"}
    assert "exec /opt/hbridge/bin/hbridge run codex go" in (target / "codex-go").read_text()


def test_shims_end_to_end(home: Home):
    """A generated shim runs through a real shell and a real hbridge."""
    target = home.path("shim-bin")
    home.catalog.write_text(f'[settings]\nself = "{" ".join(hbridge_command())}"\n')
    home.ok("install-shims", "--dir", str(target))
    result = subprocess.run([str(target / "cxuse"), "go"], env=home.env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "codex: go" in result.stdout
    result = subprocess.run([str(target / "cxuse")], env=home.env, capture_output=True, text=True)
    assert "go" in result.stdout


def test_self_command_defaults_to_this_binary(home: Home):
    """With no settings.self, configs name the running hbridge by path."""
    home.catalog.write_text("")
    home.ok("use", "claude", "go")
    helper = home.read_json(".claude/settings.json")["apiKeyHelper"]
    assert helper.endswith(" key opencode-go")
    assert "hbridge" in helper
