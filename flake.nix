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
        # The Rust implementation. Its build runs the spec suite (spec/).
        harness-bridge = pkgs.callPackage ./nix/package-rust.nix { };
        # The original Python implementation, kept while the Rust one beds in.
        harness-bridge-python = pkgs.callPackage ./nix/package.nix { };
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
              # Rust engine (rust/)
              cargo
              rustc
              clippy
              rustfmt
              rust-analyzer
              # Desktop app (rust/desktop): the Tauri CLI
              cargo-tauri
              # Python reference implementation and the shared spec tests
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

      # Both package builds run their tests; the Rust one also runs spec/.
      checks = forAll (pkgs: {
        harness-bridge = self.packages.${pkgs.stdenv.hostPlatform.system}.harness-bridge;
        harness-bridge-python = self.packages.${pkgs.stdenv.hostPlatform.system}.harness-bridge-python;
      });

      overlays.default = final: _prev: {
        harness-bridge = final.callPackage ./nix/package-rust.nix { };
      };

      homeManagerModules.default = import ./nix/hm-module.nix self;

      formatter = forAll (pkgs: pkgs.nixfmt);
    };
}
