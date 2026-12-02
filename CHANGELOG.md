# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
uses [Semantic Versioning](https://semver.org/).

All 0.x releases are **alpha**: commands, the catalog format and the files
hbridge writes may change between minor versions.

## [Unreleased]

### Changed

- Dependency updates are taken by hand, one at a time: Dependabot is gone and
  CI runs `cargo audit` on `rust/Cargo.lock` instead. The release workflow
  bundles its downloads with `actions/upload-artifact@v7` and unpacks them
  with `actions/download-artifact@v8`, which fails on a digest mismatch.

## [0.3.0] - 2026-11-30

### Added

- **Windows (experimental):** the CLI and desktop app build for Windows, with
  `.cmd` shims, and releases include a `.zip`, an `.msi` and an NSIS
  installer. Untested on a real Windows machine so far.
- Releases include prebuilt CLI binaries and desktop app packages for macOS
  (universal) and Linux (x86_64, arm64), with `SHA256SUMS`.

### Changed

- The behaviour spec is now Rust integration tests (`rust/hbridge/tests`), so
  `cargo test` runs everything and the project needs no Python outside the
  README media script.

## [0.2.0] - 2026-11-29

### Added

- **Harness Bridge desktop app** (`packages.harness-bridge-desktop`,
  `programs.hbridge.desktop.enable`): a menu bar switch with one sub-menu per
  harness, the routing page in a native window served from inside the app,
  and a restart item when Nix installs a newer build. Menu bar only on macOS.
- **OpenCode** as a harness (`ocuse`, `opencode-go`, `opencode-or`). Its
  subscription is OpenCode Go. Switches write `model` / `small_model`, reload
  every folder a running OpenCode 2.x server has loaded, and one-shots pass
  the model as inline config with `--standalone`.
- Stored OpenCode keys and logins are also read from 2.x's `account.json`.
- The routing page warns when it runs an older build than the installed one.
- `spec/`: an implementation-independent behaviour spec (92 cases) that every
  build runs.

### Changed

- **Rewritten in Rust**: one native binary with no runtime dependencies.
  Same commands, catalog, shims and routing page; wrapped launches start
  about twice as fast. The Python implementation is the `v0.1.0` tag.
- Provider cards in the routing page grow with their outlet instead of
  overflowing it, and the snackbar shows above the cards.

### Fixed

- `hbridge ... | head` exits quietly instead of failing on a closed pipe.

## [0.1.0] - 2026-11-28

### Added

- First release (Python): `hbridge use` / `run` / `status` / `key` / `login`
  for Claude Code, Codex, Kilo, Pi, Hermes and GitHub Copilot CLI across their
  subscriptions, OpenCode Go and OpenRouter; shims (`ccuse`, `codex-go`, ...);
  the `hbridge ui` routing page; Nix package and home-manager module.

[Unreleased]: https://github.com/R3-da/harness-bridge/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/R3-da/harness-bridge/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/R3-da/harness-bridge/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/R3-da/harness-bridge/releases/tag/v0.1.0
