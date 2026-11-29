"""Resolve API keys from the sources a catalog lists."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any

from hbridge import HBridgeError, keystore
from hbridge.catalog import Catalog
from hbridge.files import expand

OPENCODE_AUTH = "~/.local/share/opencode/auth.json"
# OpenCode 2.x keeps logins here (one active account per service).
OPENCODE_ACCOUNTS = "~/.local/share/opencode/account.json"


def opencode_entry(
    service: str, env: dict[str, str], path: str | None = None
) -> dict[str, Any] | None:
    """A stored OpenCode credential ({"type": "api", "key": ...} or an oauth entry).

    Reads auth.json (OpenCode 1.x) and then account.json (2.x), or only `path`.
    """
    if path:
        candidates = [path]
    else:
        candidates = [
            env.get("OPENCODE_AUTH_FILE") or OPENCODE_AUTH,
            env.get("OPENCODE_ACCOUNTS_FILE") or OPENCODE_ACCOUNTS,
        ]
    for candidate in candidates:
        file = expand(candidate)
        if not file.is_file():
            continue
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if isinstance(data.get("accounts"), dict):
            active = (data.get("active") or {}).get(service)
            entry = (data["accounts"].get(active) or {}).get("credential")
        else:
            entry = data.get(service)
        if isinstance(entry, dict):
            return entry
    return None


def describe(source: dict[str, Any]) -> str:
    if "env" in source:
        return f"env {source['env']}"
    if "file" in source:
        return f"file {source['file']}"
    if "command" in source:
        command = source["command"]
        return "command " + (" ".join(command) if isinstance(command, list) else str(command))
    if "opencode_auth" in source:
        return f"opencode stored credential '{source['opencode_auth']}'"
    return f"unknown source {source!r}"


def _from_source(source: dict[str, Any], env: dict[str, str]) -> str | None:
    if "env" in source:
        return env.get(source["env"]) or None
    if "file" in source:
        path = expand(source["file"])
        if path.is_file() and os.access(path, os.R_OK):
            return path.read_text(encoding="utf-8").strip() or None
        return None
    if "command" in source:
        command = source["command"]
        if isinstance(command, str):
            command = ["/bin/sh", "-c", command]
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=30, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        return result.stdout.strip() or None
    if "opencode_auth" in source:
        entry = opencode_entry(source["opencode_auth"], env, source.get("path"))
        if entry is None:
            return None
        value = entry.get(source.get("field", "key"))
        return value if isinstance(value, str) and value else None
    raise HBridgeError(f"unknown credential source {source!r}")


def resolve(
    catalog: Catalog, name: str, env: dict[str, str] | None = None
) -> tuple[str | None, list[str]]:
    """Return (key, sources tried). The key is None when nothing matched."""
    env = dict(os.environ) if env is None else env
    spec = catalog.credentials.get(name)
    if spec is None:
        raise HBridgeError(f"unknown credential '{name}'")
    # A key saved in hbridge wins over every catalog source.
    tried: list[str] = [keystore.describe()]
    saved = keystore.get(name)
    if saved:
        return saved, tried
    for source in spec.get("sources") or []:
        tried.append(describe(source))
        value = _from_source(source, env)
        if value:
            return value, tried
    return None, tried


def require(catalog: Catalog, name: str, env: dict[str, str] | None = None) -> str:
    key, tried = resolve(catalog, name, env)
    if key is None:
        where = "; ".join(tried) or "no sources configured"
        raise HBridgeError(f"no key found for credential '{name}' (tried: {where})")
    return key
