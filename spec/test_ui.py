"""`hbridge ui`: the routing page's server, driven over HTTP."""

import http.client
import json
import re
import subprocess
import time

import pytest

from conftest import VERSION, Home, hbridge_command, shown


class Server:
    def __init__(self, home: Home):
        self.home = home
        self.process = subprocess.Popen(
            [*hbridge_command(), "ui", "--port", "0", "--no-open"], env=home.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        line = self.process.stdout.readline()
        match = re.match(r"hbridge ui: http://127\.0\.0\.1:(\d+)/\?token=(\S+)", line)
        assert match, (line, self.process.stderr.read() if self.process.poll() is not None else "")
        self.port, self.token = int(match.group(1)), match.group(2)

    def request(self, method, path, *, body=None, token=True, host=None, raw=None, content_type=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if token:
            headers["X-HBridge-Token"] = self.token
        data = raw
        if body is not None:
            data = json.dumps(body)
        if data is not None:
            headers["Content-Type"] = content_type or "application/json"
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        payload = response.read()
        conn.close()
        return response.status, payload, response

    def json(self, method, path, **kwargs):
        status, payload, _ = self.request(method, path, **kwargs)
        return status, json.loads(payload)

    def state(self):
        status, data = self.json("GET", "/api/state")
        assert status == 200, data
        return data

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()


@pytest.fixture
def server(home: Home):
    srv = Server(home)
    yield srv
    srv.stop()


def tool(state, name):
    return next(t for t in state["tools"] if t["id"] == name)


def provider(state, name):
    return next(p for p in state["providers"] if p["id"] == name)


def test_state_describes_harnesses_and_providers(home: Home):
    (home.bin / "kilo").unlink()
    home.env["OPENROUTER_API_KEY"] = "or-secret"
    srv = Server(home)
    try:
        status, payload, _ = srv.request("GET", "/api/state")
        assert status == 200
        assert b"or-secret" not in payload  # keys never reach the page
        state = json.loads(payload)
    finally:
        srv.stop()
    assert [t["id"] for t in state["tools"]] == ["claude", "codex", "opencode", "kilo", "pi", "hermes", "copilot"]
    assert tool(state, "kilo")["installed"] is False
    claude = tool(state, "claude")
    assert claude["installed"] is True and claude["provider"] == "anthropic"
    assert claude["detail"] == "default models"
    assert claude["login"]["command"] == "claude auth login"
    codex = tool(state, "codex")
    assert codex["label"] == "Codex"
    assert codex["supported"] == ["openai", "go", "openrouter"]
    assert codex["models"]["go"] == "deepseek-v4.1-flash"
    assert tool(state, "claude")["models"]["go"] == "claude-haiku-5-5"
    assert codex["one_shots"]["openrouter"] == "codex-or"
    assert codex["switch_command"] == "cxuse"
    assert codex["subscription"] == "openai"
    assert codex["binary"] == shown(home.bin / "codex")
    assert codex["config"] == shown(home.path(".codex/config.toml"))
    assert tool(state, "opencode")["switch_command"] == "ocuse"
    assert tool(state, "opencode")["login"] is None
    assert provider(state, "openrouter")["has_key"] is True
    assert provider(state, "openrouter")["key_source"] == "env OPENROUTER_API_KEY"
    assert provider(state, "go")["has_key"] is False and provider(state, "go")["key_tried"]
    assert provider(state, "anthropic")["has_key"] is None
    assert provider(state, "go")["label"] == "OpenCode Go"
    assert state["sandbox"] == str(home.root)
    assert state["version"] == VERSION
    assert state["catalog"] == ["built-in", shown(home.catalog)]
    assert state["keystore"].startswith("hbridge (")
    assert state["outdated_by"] is None


def test_state_lists_files(server: Server, home: Home):
    kilo = {f["label"]: f for f in tool(server.state(), "kilo")["files"]}
    assert set(kilo) == {"config", "model state"}
    assert kilo["model state"]["path"] == shown(home.path(".local/state/kilo/model.json"))
    assert kilo["model state"]["exists"] is False
    copilot = {f["label"] for f in tool(server.state(), "copilot")["files"]}
    assert copilot == {"config", "BYOK providers"}


def test_page_requires_token(server: Server):
    assert server.request("GET", "/", token=False)[0] == 403
    status, body, response = server.request("GET", f"/?token={server.token}", token=False)
    assert status == 200
    assert response.getheader("Content-Type") == "text/html; charset=utf-8"
    assert response.getheader("Cache-Control") == "no-store"
    assert server.token.encode() in body
    assert b"__HBRIDGE_TOKEN__" not in body
    assert b"<title>" in body


def test_api_rejects_missing_token_and_foreign_host(server: Server):
    assert server.request("GET", "/api/state", token=False)[0] == 403
    assert server.request("GET", "/api/state", host="evil.example:80")[0] == 403
    assert server.request("GET", "/api/state", host=f"localhost:{server.port}")[0] == 200
    assert server.request("GET", "/nope")[0] == 404


def test_use_switches_and_returns_state(server: Server, home: Home):
    status, result = server.json("POST", "/api/use", body={"tool": "codex", "provider": "go"})
    assert status == 200, result
    assert result["message"].startswith("codex: go")
    assert tool(result["state"], "codex")["provider"] == "go"
    assert 'model_provider = "opencode_go"' in home.path(".codex/config.toml").read_text()


def test_use_errors(server: Server, home: Home):
    status, body = server.json("POST", "/api/use", body={"tool": "claude", "provider": "openai"})
    assert status == 422 and "unknown provider" in body["error"]
    (home.bin / "pi").unlink()
    status, body = server.json("POST", "/api/use", body={"tool": "pi", "provider": "go"})
    assert status == 422 and "not installed" in body["error"]
    assert server.json("POST", "/api/use", body={"oops": 1})[0] == 400
    assert server.request("POST", "/api/use", raw="not json")[0] == 400
    assert server.request("POST", "/api/use", raw="{}", content_type="text/plain")[0] == 415
    assert server.request("POST", "/api/use", body={"tool": "codex", "provider": "go"}, token=False)[0] == 403
    assert server.request("POST", "/api/nope", body={})[0] == 404


def test_key_endpoints_never_echo_the_key(server: Server, home: Home):
    secret = "sk-or-test-secret-123456"
    status, payload, _ = server.request("POST", "/api/key", body={"credential": "openrouter", "key": secret})
    assert status == 200, payload
    assert secret.encode() not in payload
    data = json.loads(payload)
    assert data["message"].startswith("saved in hbridge (")
    assert provider(data["state"], "openrouter")["has_key"] and provider(data["state"], "openrouter")["key_saved"]
    status, payload, _ = server.request("GET", "/api/state")
    assert secret.encode() not in payload
    status, payload, _ = server.request("POST", "/api/key", body={"credential": "openrouter", "key": "bad key here"})
    assert status == 422 and b"bad key here" not in payload
    status, payload, _ = server.request("POST", "/api/key", body={"credential": "nope", "key": secret})
    assert status == 422 and secret.encode() not in payload
    status, data = server.json("POST", "/api/key/remove", body={"credential": "openrouter"})
    assert status == 200 and data["message"] == "removed"
    assert not provider(data["state"], "openrouter")["has_key"]
    assert server.json("POST", "/api/key/remove", body={"credential": "openrouter"})[1]["message"] == "nothing saved in hbridge"
    for path in home.root.rglob("*"):
        if path.is_file() and "keys" not in path.parts:
            assert secret not in path.read_text(errors="ignore")


def test_login_starts_the_harness_login(server: Server, home: Home):
    home.fake("codex", "#!/bin/sh\n"
              'if [ "$1 $2" = "login status" ]; then echo "Not logged in"; exit 1; fi\n'
              'echo "Open https://auth.example.test/login?x=1 to sign in"; sleep 5\n')
    status, data = server.json("POST", "/api/login", body={"tool": "codex"})
    assert status == 200, data
    assert data["message"] == "https://auth.example.test/login?x=1"
    login = tool(data["state"], "codex")["login"]
    assert login["running"] is True and login["command"] == "codex login"
    status, data = server.json("POST", "/api/login", body={"tool": "codex"})
    assert data["message"] == "login already in progress"


def test_login_that_needs_a_terminal_says_so(server: Server, home: Home):
    home.fake("codex", "#!/bin/sh\necho 'stdin is not a terminal' >&2; exit 2\n")
    status, body = server.json("POST", "/api/login", body={"tool": "codex"})
    assert status == 422
    assert "codex login" in body["error"] and "stdin is not a terminal" in body["error"]


def test_login_that_fails_later_reports_why(server: Server, home: Home):
    home.fake("codex", "#!/bin/sh\n"
              'if [ "$1 $2" = "login status" ]; then echo "Not logged in"; exit 1; fi\n'
              'echo "Open https://auth.example.test/x"; sleep 3.5; echo "A keychain cannot be found"; exit 1\n')
    assert server.json("POST", "/api/login", body={"tool": "codex"})[0] == 200
    time.sleep(1.5)
    login = tool(server.state(), "codex")["login"]
    assert login["running"] is False
    assert "keychain cannot be found" in login["error"]


def test_login_status_is_checked_in_the_background(server: Server, home: Home):
    home.fake("codex", '#!/bin/sh\n[ "$1 $2" = "login status" ] && { echo "Logged in using ChatGPT"; exit 0; }\nexit 0\n')
    first = tool(server.state(), "codex")["login"]
    assert first["checking"] is True or first["logged_in"] is True
    deadline = time.time() + 10
    while time.time() < deadline:
        login = tool(server.state(), "codex")["login"]
        if login["logged_in"] is True:
            break
        time.sleep(0.2)
    assert login["logged_in"] is True and login["checking"] is False


def test_claude_json_login_status(server: Server, home: Home):
    home.fake("claude", '#!/bin/sh\n[ "$1 $2" = "auth status" ] && { echo \'{"loggedIn": false}\'; exit 0; }\nexit 0\n')
    deadline = time.time() + 10
    while time.time() < deadline:
        login = tool(server.state(), "claude")["login"]
        if login["logged_in"] is not None:
            break
        time.sleep(0.2)
    assert login["logged_in"] is False
