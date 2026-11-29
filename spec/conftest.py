"""Black-box spec for hbridge: every test drives a real hbridge binary.

The binary under test is $HBRIDGE_BIN (a path, or a command line); by
default the debug build in rust/target/debug/hbridge (`cargo build` first):

    cd rust && cargo build && cd .. && pytest spec
    HBRIDGE_BIN=/path/to/hbridge pytest spec

Each test gets an isolated home with fake harness binaries on PATH and a
clean environment; nothing reads the real machine's configs or keychain.
"""

from __future__ import annotations

import json
import os
import pwd
import shlex
import stat
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

HERMES_FAKE = f"""#!{sys.executable}
import json, os, sys
path = os.path.join(os.environ["HERMES_HOME"], "fake.json")
data = json.load(open(path)) if os.path.exists(path) else {{}}
args = sys.argv[1:]
if args[:2] == ["config", "set"]:
    data[args[2]] = args[3]
    json.dump(data, open(path, "w"))
elif args[:2] == ["config", "get"]:
    print(data.get(args[2], ""))
"""


DEFAULT_BIN = ROOT / "rust" / "target" / "debug" / "hbridge"
# The version hbridge reports, from the workspace manifest.
VERSION = tomllib.loads((ROOT / "rust" / "Cargo.toml").read_text())["workspace"]["package"]["version"]


def hbridge_command() -> list[str]:
    explicit = os.environ.get("HBRIDGE_BIN")
    if explicit:
        parts = shlex.split(explicit)
        first = Path(parts[0])
        if not first.is_absolute() and (ROOT / first).exists():
            parts[0] = str(ROOT / first)
        return parts
    if not DEFAULT_BIN.exists():
        pytest.exit(f"{DEFAULT_BIN} is missing: run `cargo build` in rust/, or set HBRIDGE_BIN", 2)
    return [str(DEFAULT_BIN)]


def shown(path) -> str:
    """A path as hbridge displays it: under the account's real home as ~/...

    (In a sandboxed build the account home can contain the test's temporary
    directory, so the expected value has to follow the same rule.)"""
    text = str(path)
    home = pwd.getpwuid(os.getuid()).pw_dir
    return text.replace(home + "/", "~/") if home not in ("", "/") else text


def exe(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@dataclass
class Status:
    provider: str | None  # None: unrecognised; "-": not installed
    detail: str


@dataclass
class Home:
    """An isolated machine: a home directory, fake harnesses and an env."""

    root: Path
    env: dict[str, str] = field(default_factory=dict)

    @property
    def bin(self) -> Path:
        return self.root / "bin"

    @property
    def catalog(self) -> Path:
        return self.root / "catalog.toml"

    def path(self, relative: str) -> Path:
        return self.root / relative

    def write(self, relative: str, text: str) -> Path:
        path = self.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def write_json(self, relative: str, value) -> Path:
        return self.write(relative, json.dumps(value))

    def read_json(self, relative: str):
        return json.loads(self.path(relative).read_text())

    def fake(self, name: str, script: str) -> Path:
        return exe(self.bin / name, script)

    # -- running hbridge ---------------------------------------------------

    def run(self, *args: str, input: str | None = None, env: dict[str, str] | None = None,
            check: bool | None = None) -> subprocess.CompletedProcess[str]:
        full_env = {**self.env, **(env or {})}
        result = subprocess.run(
            [*hbridge_command(), *args], env=full_env, input=input,
            capture_output=True, text=True, timeout=60,
        )
        if check:
            assert result.returncode == 0, (args, result.stdout, result.stderr)
        return result

    def ok(self, *args: str, **kwargs) -> str:
        """Run hbridge, require success, return stdout."""
        return self.run(*args, check=True, **kwargs).stdout

    def fails(self, *args: str, **kwargs) -> str:
        """Run hbridge, require exit status 1, return stderr."""
        result = self.run(*args, **kwargs)
        assert result.returncode == 1, (args, result.stdout, result.stderr)
        return result.stderr

    def status(self, tool: str) -> Status:
        line = self.ok("status", tool).strip().splitlines()[-1]
        name, provider, *rest = line.split(None, 2)
        detail = rest[0] if rest else ""
        return Status(None if provider == "unrecognised" else provider, detail)

    def launch(self, tool: str, *rest: str, env: dict[str, str] | None = None) -> dict:
        """`hbridge run --print`: {"argv", "env" (set/changed), "unset"}."""
        return json.loads(self.ok("run", "--print", tool, *rest, env=env))


PASSTHROUGH = ("TMPDIR", "LANG", "LC_ALL")


@pytest.fixture
def home(tmp_path) -> Home:
    root = tmp_path
    h = Home(root)
    for name in ("claude", "codex", "opencode", "kilo", "pi", "copilot"):
        h.fake(name, "#!/bin/sh\nexit 0\n")
    h.fake("hermes", HERMES_FAKE)
    dirs = {
        "HOME": root,
        "XDG_CONFIG_HOME": root / ".config",
        "XDG_STATE_HOME": root / ".local/state",
        "XDG_CACHE_HOME": root / ".cache",
        "CLAUDE_CONFIG_DIR": root / ".claude",
        "CODEX_HOME": root / ".codex",
        "PI_CODING_AGENT_DIR": root / ".pi/agent",
        "HERMES_HOME": root / ".hermes",
        "COPILOT_HOME": root / ".copilot",
    }
    for value in dirs.values():
        Path(value).mkdir(parents=True, exist_ok=True)
    env = {k: os.environ[k] for k in PASSTHROUGH if k in os.environ}
    env.update({k: str(v) for k, v in dirs.items()})
    # Basic tools (sh, cat, sleep) for the fake harnesses; a sandboxed build
    # without /usr/bin passes its own in HBRIDGE_SPEC_PATH.
    extra = os.environ.get("HBRIDGE_SPEC_PATH", "")
    env["PATH"] = os.pathsep.join(p for p in [str(h.bin), extra, "/usr/bin", "/bin"] if p)
    env["HBRIDGE_CATALOG"] = str(h.catalog)
    env["HBRIDGE_KEYSTORE"] = "file"  # never the real Keychain
    h.env = env
    h.catalog.write_text('[settings]\nself = "hbridge"\n')
    return h


@pytest.fixture
def go_key(home: Home) -> str:
    home.write_json(".local/share/opencode/auth.json", {"opencode-go": {"type": "api", "key": "go-secret"}})
    return "go-secret"
