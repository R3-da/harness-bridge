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
        harness-bridge = pkgs.callPackage ./nix/package.nix { };
        default = harness-bridge;
      });

      # Everything the project needs to build and test comes from here, not
      # from the host: `direnv allow` (see .envrc) or `nix develop`.
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            # Rust engine (rust/)
            cargo
            rustc
            clippy
            rustfmt
            rust-analyzer
            # Python reference implementation and the shared spec tests
            (python3.withPackages (ps: [ ps.pytest ]))
          ];
          # rust-analyzer finds the standard library sources here.
          RUST_SRC_PATH = "${pkgs.rustPlatform.rustLibSrc}";
        };
      });

      # The package build runs the test suite.
      checks = forAll (pkgs: {
        harness-bridge = self.packages.${pkgs.stdenv.hostPlatform.system}.harness-bridge;
      });

      overlays.default = final: _prev: {
        harness-bridge = final.callPackage ./nix/package.nix { };
      };

      homeManagerModules.default = import ./nix/hm-module.nix self;

      formatter = forAll (pkgs: pkgs.nixfmt);
    };
}
