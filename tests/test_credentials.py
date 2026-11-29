import json
import sys

import pytest

from hbridge import HBridgeError, credentials, keystore
from hbridge.catalog import Catalog


def test_env_beats_opencode_auth(catalog, go_key, monkeypatch):
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "from-env")
    assert credentials.require(catalog, "opencode-go") == "from-env"


def test_opencode_auth_fallback(catalog, go_key):
    key, tried = credentials.resolve(catalog, "opencode-go")
    assert key == go_key
    assert tried[-1].startswith("opencode auth.json")


def test_file_and_command_sources(home):
    (home / "k").write_text("file-key\n")
    (home / "catalog.toml").write_text(
        f'''[credentials.openrouter]
sources = [{{ file = "{home}/missing" }}, {{ command = ["{sys.executable}", "-c", "print('cmd-key')"] }}]
[credentials.opencode-go]
sources = [{{ file = "{home}/k" }}]
'''
    )
    catalog = Catalog.load()
    assert credentials.require(catalog, "openrouter") == "cmd-key"
    assert credentials.require(catalog, "opencode-go") == "file-key"


def test_missing_key_lists_sources(catalog):
    with pytest.raises(HBridgeError, match=r"tried: hbridge \(.*\); env OPENROUTER_API_KEY"):
        credentials.require(catalog, "openrouter")


def test_saved_key_wins_and_removal_falls_back(catalog, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-1234")
    keystore.put("openrouter", "saved-key-5678")
    key, tried = credentials.resolve(catalog, "openrouter")
    assert key == "saved-key-5678" and tried == [keystore.describe()]
    path = keystore._dir() / "openrouter"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert keystore.remove("openrouter") is True
    assert credentials.require(catalog, "openrouter") == "env-key-1234"
    assert keystore.remove("openrouter") is False


@pytest.mark.parametrize("bad", ["", "short", "has space in it", 'quo"te-key-123', "back\\slash-key"])
def test_malformed_keys_are_rejected_without_echo(bad):
    with pytest.raises(HBridgeError) as error:
        keystore.put("openrouter", bad)
    assert bad.strip() == "" or bad not in str(error.value)
