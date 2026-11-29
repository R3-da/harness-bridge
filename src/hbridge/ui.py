"""`hbridge ui`: a local web page for linking harnesses to providers.

The server listens on 127.0.0.1 only, and every API call must carry the
random token from the URL that `hbridge ui` prints and opens. Requests whose
Host header is not the loopback address are refused, which blocks DNS
rebinding from a web page. Keys never leave the server: the page only learns
whether a credential resolves and from which kind of source.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import os
import pwd
import secrets
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from hbridge import HBridgeError, __version__, credentials, keystore, shims, tools
from hbridge.catalog import Catalog

MAX_BODY = 64 * 1024


def page_html() -> str:
    return resources.files("hbridge").joinpath("ui.html").read_text("utf-8")


def _one_shot(catalog: Catalog, tool: str, provider: str) -> str:
    spec = catalog.tool(tool)
    prefix = Path(str(spec.get("command") or spec.get("binary") or tool)).name
    names = catalog.providers.get(provider, {}).get("shim_names") or [provider]
    return f"{prefix}-{min(names, key=len)}"


def user_home() -> str:
    """The account's real home, even when $HOME points at a sandbox."""
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return str(Path.home())


def display(text: str | None) -> str | None:
    """Show paths under the real home directory as ~/... (sandbox paths stay full)."""
    if not text:
        return text
    home = user_home()
    return text.replace(home + "/", "~/") if home not in ("", "/") else text


# Login status commands start a whole harness (about a second each), so they
# run in the background and the page gets the last answer straight away.
_login_cache: dict[str, tuple[float, bool | None]] = {}
_login_checking: set[str] = set()
_login_lock = threading.Lock()
LOGIN_TTL = 15.0


def _check_login(tool: tools.Tool) -> None:
    try:
        value = tool.logged_in()
    finally:
        with _login_lock:
            _login_checking.discard(tool.name)
    with _login_lock:
        _login_cache[tool.name] = (time.monotonic(), value)


def login_state(tool: tools.Tool, running: bool) -> tuple[bool | None, bool]:
    """(last known login state, whether a check is still pending)."""
    with _login_lock:
        cached = _login_cache.get(tool.name)
        stale = cached is None or time.monotonic() - cached[0] >= (2.0 if running else LOGIN_TTL)
        if stale and tool.name not in _login_checking:
            _login_checking.add(tool.name)
            threading.Thread(target=_check_login, args=(tool,), daemon=True).start()
        return (cached[1] if cached else None), cached is None


# A harness's status comes from its own files (Hermes's takes two CLI calls,
# about a second), so it is cached until one of those files changes.
_status_cache: dict[str, tuple[Any, Any]] = {}


def _fingerprint(tool: tools.Tool) -> tuple[Any, ...]:
    marks = []
    for _, path in tool.files():
        try:
            info = path.stat()
            marks.append((str(path), info.st_mtime_ns, info.st_size))
        except OSError:
            marks.append((str(path), None, None))
    return (tuple(marks), repr(tool.spec))


def cached_status(tool: tools.Tool) -> Any:
    key = _fingerprint(tool)
    hit = _status_cache.get(tool.name)
    if hit and hit[0] == key:
        return hit[1]
    status = tool.status()
    _status_cache[tool.name] = (key, status)
    return status


def build_state(
    catalog: Catalog, logins: dict[str, Any] | None = None, login_errors: dict[str, str] | None = None
) -> dict[str, Any]:
    """Everything the page draws. Contains no secrets."""
    logins = {} if logins is None else logins
    login_errors = {} if login_errors is None else login_errors
    # A login that just finished: forget it, keep why it failed, re-check status.
    for name in [n for n, login in logins.items() if login.poll() is not None]:
        login = logins.pop(name)
        if login.poll() != 0:
            login_errors[name] = login.failure()
        _login_cache.pop(name, None)
    store = keystore.describe()
    providers = []
    for name, spec in catalog.providers.items():
        credential = spec.get("credential")
        key_source = None
        has_key = None
        key_tried: list[str] = []
        if credential:
            key, tried = credentials.resolve(catalog, credential)
            has_key = key is not None
            key_source = tried[-1] if key is not None else None
            key_tried = [display(t) or t for t in tried]
        providers.append(
            {
                "id": name,
                "label": spec.get("label") or name,
                "description": spec.get("description") or "",
                "credential": credential,
                "has_key": has_key,
                "key_source": display(key_source),
                "key_tried": key_tried,
                "key_saved": key_source == store,
            }
        )

    harnesses = []
    for name in tools.configured(catalog):
        tool = tools.get(catalog, name)
        binary = tools.which(tool.spec.get("binary") or tool.name, dict(os.environ))
        entry: dict[str, Any] = {
            "id": name,
            "label": tool.spec.get("label") or name,
            "installed": binary is not None,
            "binary": display(binary),
            "config": display(str(tool.config_path())),
            "files": [
                {"label": label, "path": display(str(path)), "exists": path.exists()}
                for label, path in tool.files()
            ],
            "subscription": tool.spec.get("subscription"),
            "supported": list(catalog.tool_providers(name)),
            "models": {
                provider: spec.get("model")
                or (spec.get("env") or {}).get("ANTHROPIC_DEFAULT_SONNET_MODEL")
                or "tool default"
                for provider, spec in catalog.tool_providers(name).items()
            },
            "one_shots": {
                provider: _one_shot(catalog, name, provider)
                for provider in catalog.tool_providers(name)
            },
            "switch_command": tool.spec.get("switch_command")
            or shims.DEFAULT_SWITCH.get(name),
            "provider": None,
            "detail": "",
            "error": None,
            "login": None,
        }
        argv = tool.login_argv() if binary is not None else None
        if argv is not None:
            running = name in logins and logins[name].poll() is None
            logged_in, checking = login_state(tool, running)
            entry["login"] = {
                "command": shlex.join([Path(argv[0]).name, *argv[1:]]),
                "logged_in": logged_in,
                "checking": checking,
                "running": running,
                "error": None if running or logged_in else login_errors.get(name),
            }
        if binary is not None:
            try:
                status = cached_status(tool)
                entry["provider"] = status.provider
                entry["detail"] = display(status.detail)
            except HBridgeError as error:
                entry["error"] = str(error)
        harnesses.append(entry)
    return {
        "version": __version__,
        "catalog": [display(source) for source in catalog.sources],
        "catalog_missing": [display(source) for source in catalog.missing],
        "home": user_home(),
        "keystore": store,
        "sandbox": str(Path.home()) if str(Path.home()) != user_home() else None,
        "outdated_by": outdated_by(),
        "providers": providers,
        "tools": harnesses,
    }


def _store_package(path: str | os.PathLike[str]) -> str | None:
    """The /nix/store/<hash>-<name> directory a path lives in, if any."""
    parts = Path(os.path.realpath(path)).parts
    if len(parts) > 3 and parts[1:3] == ("nix", "store"):
        return str(Path(*parts[:4]))
    return None


def outdated_by() -> str | None:
    """The newer installed hbridge, when this page runs an older build.

    `hbridge ui` keeps running across a package update, and an old page
    would keep switching with old code. Only Nix store builds are compared.
    """
    running = _store_package(__file__)
    installed = shutil.which("hbridge")
    if not running or not installed:
        return None
    current = _store_package(installed)
    return current if current and current != running else None


class Login:
    """A harness login running in the background, with its captured output."""

    def __init__(self, argv: list[str]):
        self.log = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def poll(self) -> int | None:
        return self.process.poll()

    def output(self) -> str:
        self.log.seek(0)
        return self.log.read(64 * 1024).decode("utf-8", "replace")

    def failure(self) -> str:
        lines = [line.strip() for line in self.output().splitlines() if line.strip()]
        return " ".join(lines[-2:])[:300] or f"exited with code {self.poll()}"


class UIServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, catalog_path: Path | None):
        super().__init__(("127.0.0.1", port), Handler)
        self.token = secrets.token_urlsafe(24)
        self.catalog_path = catalog_path
        self.lock = threading.Lock()
        self.logins: dict[str, Login] = {}
        self.login_errors: dict[str, str] = {}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/?token={self.token}"

    def allowed_hosts(self) -> set[str]:
        port = self.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def catalog(self) -> Catalog:
        # Reload on every request so catalog edits show up without a restart.
        return Catalog.load(self.catalog_path)


class Handler(BaseHTTPRequestHandler):
    server: UIServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: Any) -> None:
        self._send(status, json.dumps(value).encode(), "application/json")

    def _guard(self, *, token_in_query: bool = False) -> bool:
        if self.headers.get("Host", "") not in self.server.allowed_hosts():
            self._json(HTTPStatus.FORBIDDEN, {"error": "unexpected Host header"})
            return False
        if token_in_query:
            token = (parse_qs(urlsplit(self.path).query).get("token") or [""])[0]
        else:
            token = self.headers.get("X-HBridge-Token", "")
        if not secrets.compare_digest(token, self.server.token):
            self._json(HTTPStatus.FORBIDDEN, {"error": "missing or wrong token"})
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/":
            if not self._guard(token_in_query=True):
                return
            body = page_html().replace("__HBRIDGE_TOKEN__", self.server.token)
            self._send(HTTPStatus.OK, body.encode(), "text/html; charset=utf-8")
        elif path == "/api/state":
            if not self._guard():
                return
            try:
                self._json(HTTPStatus.OK, build_state(self.server.catalog(), self.server.logins, self.server.login_errors))
            except HBridgeError as error:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)})
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _body(self) -> dict[str, Any] | None:
        if self.headers.get_content_type() != "application/json":
            self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "expected JSON"})
            return None
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "bad request body"})
            return None
        try:
            request = json.loads(self.rfile.read(length))
        except ValueError:
            request = None
        if not isinstance(request, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "expected a JSON object"})
            return None
        return request

    def do_POST(self) -> None:  # noqa: N802
        routes = {
            "/api/use": self._use,
            "/api/key": self._key_set,
            "/api/key/remove": self._key_remove,
            "/api/login": self._login,
        }
        handler = routes.get(urlsplit(self.path).path)
        if handler is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        if not self._guard():
            return
        request = self._body()
        if request is None:
            return
        with self.server.lock:
            try:
                catalog = self.server.catalog()
                message = handler(catalog, request)
                state = build_state(catalog, self.server.logins, self.server.login_errors)
            except HBridgeError as error:
                self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)})
                return
            except (KeyError, TypeError):
                self._json(HTTPStatus.BAD_REQUEST, {"error": "missing or malformed fields"})
                return
        self._json(HTTPStatus.OK, {"message": message, "state": state})

    def _installed(self, catalog: Catalog, name: str) -> tools.Tool:
        tool = tools.get(catalog, str(name))
        if tools.which(tool.spec.get("binary") or tool.name, dict(os.environ)) is None:
            raise HBridgeError(f"{tool.spec.get('label') or tool.name} is not installed")
        return tool

    def _use(self, catalog: Catalog, request: dict[str, Any]) -> str:
        tool = self._installed(catalog, request["tool"])
        return tool.set(tool.resolve(str(request["provider"])))

    def _credential(self, catalog: Catalog, request: dict[str, Any]) -> str:
        name = str(request["credential"])
        if name not in catalog.credentials:
            raise HBridgeError(f"unknown credential '{name}'")
        return name

    def _key_set(self, catalog: Catalog, request: dict[str, Any]) -> str:
        name = self._credential(catalog, request)
        value = request["key"]
        if not isinstance(value, str):
            raise HBridgeError("the key must be text")
        return f"saved in {keystore.put(name, value)}"

    def _key_remove(self, catalog: Catalog, request: dict[str, Any]) -> str:
        name = self._credential(catalog, request)
        return "removed" if keystore.remove(name) else "nothing saved in hbridge"

    def _login(self, catalog: Catalog, request: dict[str, Any]) -> str:
        """Start the harness's own login in the background; it opens the browser."""
        tool = self._installed(catalog, request["tool"])
        argv = tool.login_argv()
        if argv is None:
            raise HBridgeError(f"{tool.spec.get('label') or tool.name} has no login command")
        running = self.server.logins.get(tool.name)
        if running is not None and running.poll() is None:
            return "login already in progress"
        login = Login(argv)
        self.server.logins[tool.name] = login
        self.server.login_errors.pop(tool.name, None)
        _login_cache.pop(tool.name, None)
        try:
            code = login.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            code = None
        output = login.output()
        command = shlex.join([Path(argv[0]).name, *argv[1:]])
        if code not in (None, 0):
            del self.server.logins[tool.name]
            raise HBridgeError(f"`{command}` failed here, try it in a terminal ({login.failure()})")
        urls = re.findall(r"https://[^\s'\"<>]+", output)
        return urls[0] if urls else ""


def serve(port: int = 0, catalog_path: Path | None = None, open_browser: bool = True) -> None:
    server = UIServer(port, catalog_path)
    print(f"hbridge ui: {server.url}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Timer(0.3, webbrowser.open, args=(server.url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
