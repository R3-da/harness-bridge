# Contributing

Thanks for helping. Bug reports, harness support and fixes are all welcome.

## Set up

Everything the project needs comes from its own Nix dev shell
([`flake.nix`](flake.nix)): the Rust toolchain, the Tauri CLI for the
desktop app (plus its webview libraries on Linux), and Python with pytest
for the behaviour spec. Nothing is installed globally.

```sh
direnv allow            # once; or prefix commands with `nix develop -c`
```

## Layout

| Path | What |
| --- | --- |
| `rust/hbridge` | The `hbridge` crate: library (catalog, keys, harness adapters, shims, routing page server) and the CLI |
| `rust/hbridge/assets` | The built-in catalog and the routing page, embedded in the binary |
| `rust/desktop` | The desktop app (Tauri): menu bar switch + routing page window |
| `spec` | Black-box behaviour spec: drives a real `hbridge` binary through its CLI, files and HTTP API |
| `nix` | Packages and the home-manager module |
| `scripts/dev` | Run this checkout's hbridge against a sandboxed home |

## Build and test

```sh
cd rust
cargo build                                   # CLI and desktop app
cargo test -p hbridge                         # unit tests
cargo fmt --all && cargo clippy --workspace --all-targets -- -D warnings
cd ..
pytest spec                                   # behaviour spec, against rust/target/debug/hbridge
nix flake check                               # what CI runs: both packages, sandboxed
```

The spec uses fake harness binaries and a temporary `HOME`; it never reads or
writes your real configuration or Keychain. `HBRIDGE_BIN=/path/to/hbridge
pytest spec` runs it against another build.

To try a change by hand:

```sh
dev status              # this checkout's hbridge, configs in ~/.hbridge-sandbox
dev --real status       # against your real configs
cd rust && cargo run -p hbridge-desktop   # the desktop app
```

## README media

The screenshots and the demo GIF in `docs/assets/` come from a throwaway demo
home, never your real setup. After a visible UI change, regenerate them:

```sh
(cd rust && cargo build -p hbridge)
nix develop .#media -c python scripts/capture_media.py
```

## Changes

- Behaviour users can see gets a test in `spec/` (it is the contract the
  binary keeps). Internals can use `cargo test`.
- Keep harness quirks documented in the README's "Harness notes".
- Add a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md).
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/)
  (`feat:`, `fix:`, `docs:`, ...).

## Adding a harness

1. Add its section to `rust/hbridge/assets/default_catalog.toml`.
2. Add an adapter in `rust/hbridge/src/tools.rs` (`Kind`, `ADAPTERS`, and the
   `set` / `status` / `launch_args` arms) and its switch command in
   `rust/hbridge/src/shims.rs`.
3. Cover the permanent switch, status and a one-shot launch in
   `spec/test_harnesses.py`.
4. Document where it keeps its provider in the README.
