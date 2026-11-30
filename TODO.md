# TODO

Open work, roughly in order. Done items move to [CHANGELOG.md](CHANGELOG.md).

## Keys and logins

- [ ] Option to also write OpenCode's own credential store, so OpenCode
      shares a key saved in hbridge.
- [ ] Show subscription login state in `hbridge status` and `hbridge doctor`,
      for example whether Codex's `auth.json` holds a ChatGPT login.
- [ ] `hbridge doctor` and the routing page: warn when a harness's own stored
      key differs from the one hbridge resolves (OpenCode's background server
      only uses its own store).

## Desktop app

- [ ] Single instance: opening the app again focuses the running one.
- [ ] Launch at login (launchd agent / systemd user unit from the
      home-manager module), starting with `--background`.
- [ ] Native notifications instead of `osascript` / `notify-send`.

## Later

- [ ] `hbridge check [tool] [provider]`: a routing smoke test that sends a
      tiny prompt through each installed harness and reports the model that
      answered (Codex's `model:`/`provider:` header, Kilo's `> code · <model>`
      line, Claude Code's `modelUsage`, Hermes's `init` event).
- [ ] Releases: prebuilt binaries on GitHub releases, and `cargo install
      hbridge` from crates.io.
- [ ] Windows, beyond experimental: test on a real machine, run the
      black-box tests there (they use shell-script fakes today), keys in
      Credential Manager, desktop notifications.
