{
  description = "harness-bridge (hbridge): switch coding-agent harnesses between subscriptions, OpenCode Go and OpenRouter";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        # The hbridge CLI. Its build runs the unit tests and the spec (spec/).
        harness-bridge = pkgs.callPackage ./nix/package-rust.nix { };
        # The desktop app (menu bar switch + routing page window).
        harness-bridge-desktop = pkgs.callPackage ./nix/package-desktop.nix { };
        default = harness-bridge;
      });

      # Everything the project needs to build and test comes from here, not
      # from the host: `direnv allow` (see .envrc) or `nix develop`.
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages =
            with pkgs;
            [
              # The hbridge crate (rust/hbridge)
              cargo
              rustc
              clippy
              rustfmt
              rust-analyzer
              # Desktop app (rust/desktop): the Tauri CLI
              cargo-tauri
              # The behaviour spec (spec/) is a pytest suite
              (python3.withPackages (ps: [ ps.pytest ]))
            ]
            # The desktop app's webview and tray on Linux (macOS uses its SDK).
            ++ lib.optionals stdenv.hostPlatform.isLinux [
              pkg-config
              webkitgtk_4_1
              gtk3
              libsoup_3
              librsvg
              libayatana-appindicator
              openssl
            ];
          # rust-analyzer finds the standard library sources here.
          RUST_SRC_PATH = "${pkgs.rustPlatform.rustLibSrc}";
        };
      });

      # `nix flake check` builds both packages; the CLI build runs every test.
      checks = forAll (pkgs: {
        harness-bridge = self.packages.${pkgs.stdenv.hostPlatform.system}.harness-bridge;
        harness-bridge-desktop = self.packages.${pkgs.stdenv.hostPlatform.system}.harness-bridge-desktop;
      });

      overlays.default = final: _prev: {
        harness-bridge = final.callPackage ./nix/package-rust.nix { };
      };

      homeManagerModules.default = import ./nix/hm-module.nix self;

      formatter = forAll (pkgs: pkgs.nixfmt);
    };
}
