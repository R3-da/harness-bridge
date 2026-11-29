"""Keys saved by hbridge itself (`hbridge key set`, the routing page).

A saved key wins over every source the catalog lists, so adding one in
hbridge always takes effect and removing it falls back to the catalog.

Storage: the macOS Keychain (`security`) or the Linux Secret Service
(`secret-tool`), service "hbridge", account = credential name. Without
either, or with HBRIDGE_KEYSTORE=file, a 0600 file per credential under
$XDG_CONFIG_HOME/hbridge/keys/. Key values never appear in argv, logs,
errors or config files.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from hbridge import HBridgeError
from hbridge.files import expand

SERVICE = "hbridge"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# Printable ASCII without whitespace, quotes or backslashes: every real API key
# fits, and the value can be passed to `security -i` on stdin without escaping.
_KEY = re.compile(r"^[\x21\x23-\x26\x28-\x5b\x5d-\x7e]{8,4096}$")


def backend() -> str:
    forced = os.environ.get("HBRIDGE_KEYSTORE")
    if forced in ("file", "keychain", "secret-service"):
        return forced
    if platform.system() == "Darwin" and shutil.which("security"):
        return "keychain"
    if shutil.which("secret-tool") and os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return "secret-service"
    return "file"


def describe() -> str:
    kind = backend()
    if kind == "keychain":
        return "hbridge (macOS Keychain)"
    if kind == "secret-service":
        return "hbridge (Secret Service)"
    return f"hbridge ({_dir()})"


def _dir() -> Path:
    return expand(os.environ.get("XDG_CONFIG_HOME") or "~/.config") / "hbridge" / "keys"


def _check_name(name: str) -> None:
    if not _NAME.match(name):
        raise HBridgeError(f"invalid credential name {name!r}")


def clean(key: str) -> str:
    key = key.strip()
    if not _KEY.match(key):
        raise HBridgeError(
            "that doesn't look like an API key (expected 8+ printable characters, "
            "no spaces or quotes)"
        )
    return key


def _run(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv, input=stdin, capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HBridgeError(f"{argv[0]} failed: {error.__class__.__name__}") from None


def get(name: str) -> str | None:
    _check_name(name)
    kind = backend()
    if kind == "keychain":
        result = _run(["security", "find-generic-password", "-s", SERVICE, "-a", name, "-w"])
        return result.stdout.strip() or None if result.returncode == 0 else None
    if kind == "secret-service":
        result = _run(["secret-tool", "lookup", "service", SERVICE, "account", name])
        return result.stdout.strip() or None if result.returncode == 0 else None
    path = _dir() / name
    if path.is_file():
        return path.read_text(encoding="utf-8").strip() or None
    return None


def put(name: str, key: str) -> str:
    """Save a key; returns where it went. Raises on a malformed key."""
    _check_name(name)
    key = clean(key)
    kind = backend()
    if kind == "keychain":
        # `security -i` reads the command from stdin, so the key never reaches argv.
        command = f'add-generic-password -U -s {SERVICE} -a {name} -l "hbridge {name}" -w "{key}"\n'
        result = _run(["security", "-i"], stdin=command)
        if result.returncode != 0 or "error" in (result.stderr + result.stdout).lower():
            raise HBridgeError("could not save the key in the macOS Keychain")
    elif kind == "secret-service":
        result = _run(
            ["secret-tool", "store", f"--label=hbridge {name}", "service", SERVICE, "account", name],
            stdin=key,
        )
        if result.returncode != 0:
            raise HBridgeError("could not save the key in the Secret Service")
    else:
        directory = _dir()
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)
        path = directory / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(key + "\n")
        path.chmod(0o600)
    return describe()


def remove(name: str) -> bool:
    """Delete a saved key; returns whether one existed."""
    _check_name(name)
    kind = backend()
    if kind == "keychain":
        return _run(["security", "delete-generic-password", "-s", SERVICE, "-a", name]).returncode == 0
    if kind == "secret-service":
        existed = get(name) is not None
        _run(["secret-tool", "clear", "service", SERVICE, "account", name])
        return existed
    path = _dir() / name
    if path.is_file():
        path.unlink()
        return True
    return False
