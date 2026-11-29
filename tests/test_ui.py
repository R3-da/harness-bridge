import http.client
import json
import threading

import pytest

from hbridge import ui
from hbridge.catalog import Catalog


@pytest.fixture
def server(home):
    srv = ui.UIServer(0, None)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, *, body=None, token=True, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    headers = {"Host": host or f"127.0.0.1:{srv.server_address[1]}"}
    if token:
        headers["X-HBridge-Token"] = srv.token
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body)
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response.status, data


def test_state_marks_installed_and_missing(home, monkeypatch):
    (home / "bin" / "kilo").unlink()
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret")
    state = ui.build_state(Catalog.load())
    by_id = {t["id"]: t for t in state["tools"]}
    assert by_id["kilo"]["installed"] is False
    assert by_id["claude"]["installed"] is True
    assert by_id["claude"]["provider"] == "anthropic"
    assert by_id["codex"]["supported"] == ["openai", "go", "openrouter"]
    assert by_id["codex"]["one_shots"]["openrouter"] == "codex-or"
    assert by_id["codex"]["switch_command"] == "cxuse"
    providers = {p["id"]: p for p in state["providers"]}
    assert providers["openrouter"]["has_key"] is True
    assert providers["go"]["has_key"] is False
    assert providers["anthropic"]["has_key"] is None
    # Keys never reach the page.
    assert "or-secret" not in json.dumps(state)


def test_page_requires_token(server):
    status, _ = request(server, "GET", "/", token=False)
    assert status == 403
    status, body = request(server, "GET", f"/?token={server.token}", token=False)
    assert status == 200
    assert server.token.encode() in body
    assert b"__HBRIDGE_TOKEN__" not in body


def test_api_rejects_missing_token_and_foreign_host(server):
    assert request(server, "GET", "/api/state", token=False)[0] == 403
    assert request(server, "GET", "/api/state", host="evil.example:80")[0] == 403
    status, body = request(server, "GET", "/api/state")
    assert status == 200
    assert {t["id"] for t in json.loads(body)["tools"]} == {"claude", "codex", "opencode", "kilo", "pi", "hermes", "copilot"}


def test_use_switches_and_returns_state(server, home):
    status, body = request(server, "POST", "/api/use", body={"tool": "codex", "provider": "go"})
    assert status == 200, body
    result = json.loads(body)
    assert result["message"].startswith("codex: go")
    codex = next(t for t in result["state"]["tools"] if t["id"] == "codex")
    assert codex["provider"] == "go"
    assert 'model_provider = "opencode_go"' in (home / ".codex/config.toml").read_text()


def test_use_errors(server, home):
    status, body = request(server, "POST", "/api/use", body={"tool": "claude", "provider": "openai"})
    assert status == 422
    assert "unknown provider" in json.loads(body)["error"]
    (home / "bin" / "pi").unlink()
    status, body = request(server, "POST", "/api/use", body={"tool": "pi", "provider": "go"})
    assert status == 422
    assert "not installed" in json.loads(body)["error"]
    status, _ = request(server, "POST", "/api/use", body={"oops": 1})
    assert status == 400
    assert request(server, "POST", "/api/use", body={"tool": "codex", "provider": "go"}, token=False)[0] == 403


def test_paths_are_shown_relative_to_home(home, monkeypatch):
    monkeypatch.setattr(ui, "user_home", lambda: str(home))
    state = ui.build_state(Catalog.load())
    codex = next(t for t in state["tools"] if t["id"] == "codex")
    assert codex["config"] == "~/.codex/config.toml"
    assert codex["binary"] == "~/bin/codex"


def test_state_lists_files_and_key_lookup(home):
    state = ui.build_state(Catalog.load())
    by_id = {t["id"]: t for t in state["tools"]}
    kilo_files = {f["label"]: f for f in by_id["kilo"]["files"]}
    assert set(kilo_files) == {"config", "model state"}
    assert kilo_files["model state"]["path"] == str(home / ".local/state/kilo/model.json")
    assert kilo_files["model state"]["exists"] is False
    go = next(p for p in state["providers"] if p["id"] == "go")
    assert go["has_key"] is False and go["key_tried"]
    assert state["sandbox"] == str(home)  # $HOME differs from the account home


def test_sandbox_paths_are_not_shown_as_home(home):
    state = ui.build_state(Catalog.load())
    codex = next(t for t in state["tools"] if t["id"] == "codex")
    assert codex["config"] == str(home / ".codex" / "config.toml")


def test_key_endpoints_never_echo_the_key(server, home):
    secret = "sk-or-test-secret-123456"
    status, body = request(server, "POST", "/api/key", body={"credential": "openrouter", "key": secret})
    assert status == 200, body
    data = json.loads(body)
    assert secret not in body.decode()
    openrouter = next(p for p in data["state"]["providers"] if p["id"] == "openrouter")
    assert openrouter["has_key"] and openrouter["key_saved"]
    status, body = request(server, "GET", "/api/state")
    assert secret not in body.decode()
    # A malformed key is refused without quoting it back.
    status, body = request(server, "POST", "/api/key", body={"credential": "openrouter", "key": "bad key here"})
    assert status == 422 and b"bad key here" not in body
    status, body = request(server, "POST", "/api/key", body={"credential": "nope", "key": secret})
    assert status == 422 and secret.encode() not in body
    status, body = request(server, "POST", "/api/key/remove", body={"credential": "openrouter"})
    assert status == 200
    openrouter = next(p for p in json.loads(body)["state"]["providers"] if p["id"] == "openrouter")
    assert not openrouter["has_key"]
    # No config file hbridge wrote holds the key.
    for path in home.rglob("*"):
        if path.is_file() and "keys" not in path.parts:
            assert secret not in path.read_text(errors="ignore")


def test_login_starts_the_harness_login(server, home):
    import stat
    fake = home / "bin" / "codex"
    fake.write_text(
        "#!/bin/sh\n"
        'if [ "$1 $2" = "login status" ]; then echo "Not logged in"; exit 1; fi\n'
        'echo "Open https://auth.example.test/login?x=1 to sign in"; sleep 5\n'
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    status, body = request(server, "POST", "/api/login", body={"tool": "codex"})
    assert status == 200, body
    data = json.loads(body)
    assert data["message"] == "https://auth.example.test/login?x=1"
    codex = next(t for t in data["state"]["tools"] if t["id"] == "codex")
    assert codex["login"]["running"] is True and codex["login"]["command"] == "codex login"
    server.logins["codex"].process.kill()


def test_login_that_needs_a_terminal_says_so(server, home):
    import stat
    fake = home / "bin" / "codex"
    fake.write_text("#!/bin/sh\necho 'stdin is not a terminal' >&2; exit 2\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    status, body = request(server, "POST", "/api/login", body={"tool": "codex"})
    assert status == 422
    assert "codex login" in json.loads(body)["error"]


def test_login_that_fails_later_reports_why(server, home):
    import stat
    import time
    fake = home / "bin" / "codex"
    fake.write_text(
        "#!/bin/sh\n"
        'if [ "$1 $2" = "login status" ]; then echo "Not logged in"; exit 1; fi\n'
        'echo "Open https://auth.example.test/x"; sleep 3.5; echo "A keychain cannot be found"; exit 1\n'
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    status, _ = request(server, "POST", "/api/login", body={"tool": "codex"})
    assert status == 200
    time.sleep(1.5)
    status, body = request(server, "GET", "/api/state")
    codex = next(t for t in json.loads(body)["tools"] if t["id"] == "codex")
    assert codex["login"]["running"] is False
    assert "keychain cannot be found" in codex["login"]["error"]


def test_page_warns_when_hbridge_was_updated(monkeypatch, tmp_path):
    from hbridge import ui
    old = "/nix/store/aaa-harness-bridge-0.1.0/lib/python3/site-packages/hbridge/ui.py"
    monkeypatch.setattr(ui, "__file__", old)
    monkeypatch.setattr(ui.os.path, "realpath", lambda p: str(p))
    monkeypatch.setattr(ui.shutil, "which", lambda name: "/nix/store/bbb-harness-bridge-0.1.0/bin/hbridge")
    assert ui.outdated_by() == "/nix/store/bbb-harness-bridge-0.1.0"
    monkeypatch.setattr(ui.shutil, "which", lambda name: "/nix/store/aaa-harness-bridge-0.1.0/bin/hbridge")
    assert ui.outdated_by() is None
    monkeypatch.setattr(ui, "__file__", "/home/me/src/hbridge/ui.py")  # dev checkout
    assert ui.outdated_by() is None
