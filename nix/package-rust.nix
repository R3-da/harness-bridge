{
  lib,
  rustPlatform,
  python3,
  coreutils,
}:

# The Rust hbridge. Its build runs the crate's unit tests and then the whole
# implementation-independent spec (spec/) against the binary it just built.
rustPlatform.buildRustPackage {
  pname = "harness-bridge";
  version = "0.1.0";

  # The crate embeds the catalog and the routing page from src/hbridge/.
  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../rust
      ../spec
      ../src/hbridge/default_catalog.toml
      ../src/hbridge/ui.html
    ];
  };
  cargoRoot = "rust";
  # Only the CLI crate: the desktop app (rust/desktop) is its own package.
  buildAndTestSubdir = "rust/hbridge";
  cargoLock.lockFile = ../rust/Cargo.lock;

  nativeCheckInputs = [ (python3.withPackages (ps: [ ps.pytest ])) ];
  postCheck = ''
    HBRIDGE_BIN="$(find "$PWD" -path '*/release/hbridge' -type f -perm -u+x | head -n1)"
    export HBRIDGE_BIN
    export HBRIDGE_SPEC_PATH=${coreutils}/bin
    python3 -m pytest spec -q -p no:cacheprovider
  '';

  meta = {
    description = "Switch coding-agent harnesses between subscriptions, OpenCode Go and OpenRouter";
    license = lib.licenses.mit;
    mainProgram = "hbridge";
    platforms = lib.platforms.unix;
  };
}
