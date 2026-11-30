{
  lib,
  rustPlatform,
  coreutils,
}:

# The hbridge CLI. Its build runs every test: the unit tests and the
# black-box behaviour tests in rust/hbridge/tests, against the binary it built.
rustPlatform.buildRustPackage {
  pname = "harness-bridge";
  version = "0.3.0";

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../rust
    ];
  };
  cargoRoot = "rust";
  # Only the CLI crate: the desktop app (rust/desktop) is its own package.
  buildAndTestSubdir = "rust/hbridge";
  cargoLock.lockFile = ../rust/Cargo.lock;

  # The fake harnesses in the behaviour tests need sh, cat and sleep.
  preCheck = ''
    export HBRIDGE_TEST_PATH=${coreutils}/bin
  '';

  meta = {
    description = "Switch coding-agent harnesses between subscriptions, OpenCode Go and OpenRouter";
    license = lib.licenses.mit;
    mainProgram = "hbridge";
    platforms = lib.platforms.unix;
  };
}
