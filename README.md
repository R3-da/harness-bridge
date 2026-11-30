<p align="center">
  <img src="docs/assets/logo.svg" width="96" alt="harness-bridge logo">
</p>

<h1 align="center">harness-bridge</h1>

<p align="center">
  <a href="https://github.com/R3-da/harness-bridge/actions/workflows/ci.yml"><img src="https://github.com/R3-da/harness-bridge/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows%20(experimental)-lightgrey.svg" alt="macOS, Linux, and Windows (experimental)">
  <a href="https://github.com/R3-da/harness-bridge/releases"><img src="https://img.shields.io/badge/status-alpha-orange.svg" alt="Status: alpha"></a>
</p>

<p align="center">
  One catalog and one command, <code>hbridge</code>, to point your coding-agent
  harnesses at the provider you want: their own subscription, an
  <strong>OpenCode Go</strong> subscription, or <strong>OpenRouter</strong>.
</p>

> [!WARNING]
> **Alpha.** harness-bridge works day to day, but commands, the catalog format
> and the files it writes can still change between releases, and harnesses
> change their own config formats often. Check `hbridge status` after
> upgrading a harness, and expect rough edges.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshot-dark.png">
  <img src="docs/assets/screenshot-light.png" alt="hbridge ui: seven harnesses, including OpenCode, on the left, each plugged into a provider on the right; Kilo is grayed out as not installed">
</picture>

```console
$ hbridge status
claude    anthropic    default models
codex     go           deepseek-v4.1-flash
opencode  go           opencode-go/deepseek-v4.1-flash
kilo      go           opencode-go/deepseek-v4.1-flash
pi        openai       openai-codex/gpt-5.4
hermes    openrouter   openrouter/deepseek/deepseek-v4.1-flash

$ cxuse go            # Codex on OpenCode Go from now on (desktop app included)
$ ccuse sub           # Claude Code back on the Claude subscription
$ kilo-or             # one Kilo session on OpenRouter; config untouched
```

Supported harnesses: **Claude Code**, **Codex** (CLI, TUI and the ChatGPT
desktop app), **OpenCode**, **Kilo**, **Pi**, **Hermes** and **GitHub Copilot CLI**. One small
native binary (Rust), no runtime dependencies.

## Why

An OpenCode Go subscription works with many harnesses, but each one wants
its provider configured differently: an `env` block in Claude Code's
`settings.json`, `model_provider` plus a `[model_providers.*]` table in
Codex's `config.toml`, a model plus a separate state file in Kilo, and so on.
Each also has its own traps (see [Harness notes](#harness-notes)).
hbridge handles all of that from one catalog.

## Install

**Download** from [Releases](https://github.com/R3-da/harness-bridge/releases)
(macOS and Linux on x86_64 and arm64; Windows on x86_64, experimental):

- **CLI:** `hbridge-<version>-<platform>.tar.gz` (`.zip` on Windows) holds
  one binary; put `hbridge` on your `PATH`.
- **Desktop app:** `.dmg` (macOS), `.deb`, `.rpm` or `.AppImage` (Linux),
  `.msi` or `-setup.exe` (Windows).
  The macOS app isn't notarized yet: after copying it to Applications, run
  `xattr -dr com.apple.quarantine "/Applications/Harness Bridge.app"` once.

> [!NOTE]
> **Windows support is experimental.** It builds and passes its unit tests in
> CI, but hasn't been used on a real Windows machine yet. Shims are `.cmd`
> files, keys are saved in a file under your profile (no Credential Manager
> yet), and the desktop app shows no notifications. Please report what you
> find. WSL works like Linux.

**Or build** with Cargo:

```sh
cargo install --git https://github.com/R3-da/harness-bridge hbridge
hbridge install-shims        # optional: ccuse, cxuse, claude-go, codex-or, ...
hbridge doctor               # check binaries, configs and keys
```

Nix users: see [Nix and home-manager](#nix-and-home-manager).

## Two kinds of switch

| | Command | Writes config? | Reaches |
| --- | --- | --- | --- |
| **Permanent** | `hbridge use <tool> <provider>` (or `ccuse go`, …) | yes | every surface that reads the tool's config: shells, IDE extensions, desktop apps |
| **One-shot** | `hbridge run <tool> <provider> -- args` (or `codex-go`, …) | never | only the process it starts |

A permanent switch is the only way to reach surfaces that bypass your shell.
The ChatGPT desktop app, for example, runs its own bundled Codex that reads
`~/.codex/config.toml` directly. A one-shot never changes your default.

## Commands

```text
hbridge status [tool...]          current provider and model of each harness
hbridge use <tool> [provider]     permanent switch (no provider: show status)
hbridge run <tool> [provider] [-- args]
                                   launch; with a provider, only for this run
hbridge providers [tool...]       what each harness can use
hbridge key <credential>          print a key (used by config-file helpers)
hbridge key set|remove <credential>
                                   save (hidden prompt or stdin) or remove a key
hbridge key list                  where each key comes from (never the value)
hbridge login <tool>              run the harness's own subscription login
hbridge doctor                    check binaries, configs and credentials
hbridge ui [--port N] [--no-open]  the routing page in a browser
hbridge catalog [--path]          the merged catalog as JSON
hbridge init                      write a starter ~/.config/hbridge/catalog.toml
hbridge install-shims [--dir D] [--wrap] [tool...]
hbridge uninstall-shims [--dir D]
```

Tools: `claude` (`cc`), `codex` (`cx`), `opencode` (`oc`), `kilo` (`k`), `pi`, `hermes` (`h`),
`copilot` (`cp`).
Providers: `anthropic`, `openai`, `github` (`copilot`), `go` (`opencode-go`),
`openrouter` (`or`).
`sub` / `subscription` always means the tool's own subscription.

### Shims

`hbridge install-shims` writes short commands into `~/.local/bin`:

| Shim | Runs |
| --- | --- |
| `ccuse`, `cxuse`, `ocuse`, `kuse`, `piuse`, `huse`, `cpuse` | `hbridge use <tool> "$@"` |
| `<tool>-<provider>`, e.g. `claude-go`, `codex-or`, `kilo-openai` | `hbridge run <tool> <provider> -- "$@"` |
| with `--wrap`: `claude`, `codex`, … | `hbridge run <tool> default -- "$@"` |

The `--wrap` shims put the configured provider's key into plain launches.
That matters for Claude Code on OpenCode Go when you don't rely on
`apiKeyHelper`. When hbridge looks up the real binary, it skips its own
shims, so shadowing `claude` on `PATH` is safe. `uninstall-shims` only
removes files that hbridge wrote.

## Routing UI (optional)

```sh
hbridge ui            # opens the routing page in your browser
```

![Dragging Codex onto OpenCode Go, then clicking Claude Code and OpenRouter](docs/assets/demo.gif)

Your harnesses are listed on the left and providers on the right, with a
line for each current route. Drag a harness onto a provider, or click one
and then the other, to switch it. Each link is the same permanent switch as
`hbridge use`: it rewrites that harness's own config. Harnesses that aren't
installed are grayed out. While you drag, providers the harness can't use
are dimmed. A provider with no key available shows a warning. Selecting a
harness lists the matching `ccuse` / `codex-go` style commands. The page
refreshes every few seconds, so switches made from the terminal show up too.
Keyboard: Tab to a harness, Enter, Tab to a provider, Enter; Esc cancels.

Provider cards also manage access. A key provider has **Add key** (or
**Replace** / **Remove**): paste the key into a masked field and it is saved
in hbridge's key store, never shown again. A subscription card lists each
harness that signs in to it, whether it is logged in, and a **Log in** button
that starts the harness's own login (`claude auth login`, `codex login`,
`copilot login`) so you finish it in your browser. If a login needs a
terminal, the page says so and names the command to run.

The page is served by hbridge itself on `127.0.0.1` only. It needs no
extra installs. Every request must carry the random token in the
URL that `hbridge ui` prints, and requests whose `Host` is not the loopback
address are refused. Keys never reach the page; it only learns whether one
was found and from which source. Use `--no-open` to print the URL without
opening a browser, and `--port` to pick a fixed port.

## The catalog

Built-in defaults ship with hbridge: providers, credentials, and a model
per harness and provider. Your file at `~/.config/hbridge/catalog.toml` (or
`$HBRIDGE_CATALOG`) is deep-merged on top, so it only needs what you change:

```toml
# A different model for Codex on OpenCode Go.
[tools.codex.providers.go]
model = "glm-5.3"

# Claude Code on Go: Sonnet-tier work on a bigger model.
[tools.claude.providers.go.env]
ANTHROPIC_DEFAULT_SONNET_MODEL = "kimi-k3"
```

Run `hbridge catalog` to see the merged result, and
[`default_catalog.toml`](rust/hbridge/assets/default_catalog.toml) for every key,
with comments.

### Credentials

A key saved with `hbridge key set` (or **Add key** on the routing page) wins
over everything else. It goes to the macOS Keychain or the Linux Secret
Service (service `hbridge`), or to a `0600` file under
`~/.config/hbridge/keys/` when neither exists or `HBRIDGE_KEYSTORE=file` is
set. Remove it and the catalog sources apply again.

Otherwise keys are read from the sources you list, first match wins. They
are never written into a config file:

```toml
[credentials.opencode-go]
sources = [
  { env = "OPENCODE_GO_API_KEY" },
  { file = "~/.secrets/opencode-go" },
  { command = ["op", "read", "op://Private/OpenCode Go/credential"] },
  { opencode_auth = "opencode-go" },   # what `opencode auth login` stores
]
```

Some surfaces can't receive environment variables, such as Codex in the
desktop app or Claude Code in VS Code. For those, the permanent switch writes
a command that calls `hbridge key <credential>` at request time: Codex's
`[model_providers.<id>.auth]` and Claude Code's `apiKeyHelper`. By default
it stores the absolute path of the hbridge that ran the switch. If you sync
those config files across machines, set `[settings] self = "hbridge"` so
they store the bare command name instead.

## Harness notes

What each permanent switch edits, and the traps it handles:

- **Claude Code**. Edits `settings.json` (`$CLAUDE_CONFIG_DIR`, default
  `~/.claude`): sets the `env` block (base URL and model tiers) and
  `apiKeyHelper`, so the VS Code extension and other bundled binaries get the
  key too. Your other `env` keys and `model` are left alone. Switching back to
  `anthropic` removes them, and only removes an `apiKeyHelper` that hbridge
  wrote. Launches clear stray `ANTHROPIC_*` variables, which would otherwise
  override the configuration. Non-Claude models get
  `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`.
- **Codex**. Edits `config.toml` (`$CODEX_HOME`, default `~/.codex`): sets
  the top-level `model` and `model_provider` with line edits, so comments and
  layout survive, and adds the `[model_providers.<id>]` table if it is
  missing. A table you already have is never touched. Launches unset
  `OPENAI_API_KEY`, `OPENAI_BASE_URL` and `CODEX_API_KEY`, because an inherited
  key beats the ChatGPT login and would silently take you off the
  subscription. One-shots pass `-c`/`-m` before any subcommand; Codex
  requires that order. The desktop app sometimes writes a second top-level
  `model` pair; hbridge removes it.
  A provider's `models` list (slugs, or `{ slug, name }`) is written to
  `hbridge-models-<provider>.json` next to `config.toml`, and
  `model_catalog_json` points at it. Without it the ChatGPT desktop app's
  model picker only offers OpenAI's models, which another provider rejects.
  Each entry copies the shape of a model from `codex debug models --bundled`,
  so it keeps working across Codex releases. Switching to a provider without
  `models` removes the line; a `model_catalog_json` of your own is kept.
- **OpenCode**. Edits `opencode.jsonc` (or `opencode.json`) under
  `$XDG_CONFIG_HOME/opencode` (`model`, `small_model`), which OpenCode prefers
  over its recently used models, and moves the model to the top of that list
  in `$XDG_STATE_HOME/opencode/model.json`. Comments are handled as for Kilo.
  OpenCode 2.x reads these legacy keys and converts them itself. Its
  background service loads config once per project folder and keeps it, so
  a switch also reloads every folder a running service has loaded (an
  editor or Orca workspace would otherwise keep the old model); it never
  starts a service. One-shots
  pass the model as inline config (`OPENCODE_CONFIG_CONTENT`), since 2.x has
  no top-level `--model`, and add `--standalone` when the binary has it: a
  2.x session otherwise attaches to the shared background service, which
  never sees the one-shot's key or model. OpenCode's subscription is
  OpenCode Go, so `ocuse sub` means `ocuse go`. Keys stored by
  `opencode auth login` are read from `auth.json` (1.x) or `account.json`
  (2.x).
- **Kilo**. Edits `kilo.jsonc` (or `kilo.json`) under `$XDG_CONFIG_HOME/kilo`
  (`model`, `small_model`) and the active model in
  `$XDG_STATE_HOME/kilo/model.json`, which Kilo prefers over the config. A
  file with comments is backed up to `kilo.jsonc.bak` before being rewritten
  as plain JSON.
- **Pi**. Edits `~/.pi/agent/settings.json` (`$PI_CODING_AGENT_DIR`):
  `defaultProvider`, `defaultModel` and an exact `enabledModels` scope.
  One-shots pass `--provider --models --model`, plus `--api-key`, which
  beats a stale entry in Pi's `auth.json`.
- **Hermes**. Calls `hermes config set model.provider/model.default`, so
  plugins and unrelated settings are preserved. OpenCode Go requires Hermes
  0.21.5 or newer, the first release that sends the `x-opencode-session`
  header.
- **GitHub Copilot CLI**. Sets `model` in `settings.json` (`$COPILOT_HOME`,
  default `~/.copilot`). GitHub-hosted and BYOK models coexist, so switching
  to OpenCode Go or OpenRouter also adds that provider and model to
  `providers.json` when they are missing, with an `apiKeyCommand` that runs
  `hbridge key`; an entry you already have is never touched. BYOK models are
  selected as `<entry name>/<model>`. One-shots pass `--model` and point
  `COPILOT_PROVIDERS_CONFIG` at a copy with the entry, leaving your
  `providers.json` alone. Launches unset the legacy
  `COPILOT_PROVIDER_BASE_URL` / `COPILOT_PROVIDER_API_KEY`, which would
  otherwise take over.

Writes go through symlinks, so files managed by home-manager, stow or chezmoi
stay linked to your dotfiles repository. Every write is atomic and keeps the
file's permissions.

## Desktop app

`packages.harness-bridge-desktop` is a small native app (Tauri) built on the
same engine:

- **Menu bar / tray icon** with one sub-menu per installed harness: its
  providers, the current one ticked. Clicking one switches it, exactly like
  `hbridge use`, and a notification says what changed. The menu re-reads
  every harness's config every 20 seconds, so CLI switches show up too.
- **Open routing page…** shows the drag-to-link page in a native window. Its
  server runs inside the app on a private port with its own token, so there
  is no separate `hbridge ui` to keep running or up to date.
- When Nix installs a newer build, the menu offers to restart into it.

With home-manager, set `programs.hbridge.desktop.enable = true;`. On macOS
the package holds `Harness Bridge.app` under `Applications/`; link it into
`~/Applications` however your setup links Nix apps. `hbridge-desktop
--print-menu` prints what the menu would show, without a GUI.

## Nix and home-manager

```nix
{
  inputs.hbridge.url = "github:R3-da/harness-bridge";

  # in your home-manager configuration:
  imports = [ inputs.hbridge.homeManagerModules.default ];
  programs.hbridge = {
    enable = true;
    shims.wrap = true;               # claude/codex/... inject keys on launch
    harnesses = {                    # installed, and launched by store path
      claude = pkgs.claude-code;
      codex = pkgs.codex;
    };
    # Machine-specific values, generated into ~/.config/hbridge/catalog.toml:
    settings.credentials.opencode-go.sources = [
      { file = config.sops.secrets.opencode_go_api_key.path; }
    ];
    # Models you want to edit without a rebuild, in your dotfiles:
    catalogFile = "${config.home.homeDirectory}/dotfiles/hbridge.toml";
  };
}
```

With `shims.wrap`, the wrappers take over the profile's `claude`, `codex`,
… entries, so list the harnesses in `harnesses`: hbridge then launches them
by store path, and the rest of each package stays on PATH.

The module installs the package, writes `~/.config/hbridge/catalog.toml`
(with `catalogFile` as an `include`), and builds the shims from the built-in
catalog plus `settings`. It sets `settings.self` to the profile's
`bin/hbridge`, so commands written into config files survive upgrades and
garbage collection. Providers that exist only in `catalogFile` get no
one-shot shims; run `hbridge install-shims` for those.

A catalog can `include` other catalogs. They are merged before the
including file's own keys: `include = ["~/dotfiles/hbridge.toml"]`.
`nix build` runs the test suite.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: every tool comes from the
project's dev shell (`direnv allow`, or `nix develop -c ...`), and

```sh
cd rust && cargo build && cargo test   # build, then every test
nix flake check                        # what CI runs
```

`dev <args>` runs this checkout's hbridge against a sandboxed home.
Changes are listed in [CHANGELOG.md](CHANGELOG.md); planned work is in
[TODO.md](TODO.md).

## License

[MIT](LICENSE)
