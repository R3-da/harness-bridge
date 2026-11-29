{
  lib,
  stdenv,
  rustPlatform,
  cargo-tauri,
  pkg-config,
  wrapGAppsHook3,
  webkitgtk_4_1,
  gtk3,
  libsoup_3,
  librsvg,
  glib-networking,
  openssl,
  libayatana-appindicator,
}:

# Harness Bridge desktop app (rust/desktop): a menu bar switch plus the
# routing page in a native window. macOS: "Harness Bridge.app" under
# $out/Applications; Linux: the binary with its desktop entry and icons.
# Either way $out/bin/hbridge-desktop starts it.
rustPlatform.buildRustPackage {
  pname = "harness-bridge-desktop";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../rust
      ../src/hbridge/default_catalog.toml
      ../src/hbridge/ui.html
    ];
  };
  cargoRoot = "rust";
  buildAndTestSubdir = "rust/desktop";
  cargoLock.lockFile = ../rust/Cargo.lock;

  nativeBuildInputs = [
    cargo-tauri.hook
  ]
  ++ lib.optionals stdenv.hostPlatform.isLinux [
    pkg-config
    wrapGAppsHook3
  ];

  buildInputs = lib.optionals stdenv.hostPlatform.isLinux [
    webkitgtk_4_1
    gtk3
    libsoup_3
    librsvg
    glib-networking
    openssl
    libayatana-appindicator
  ];

  # The engine's tests run in the CLI package; this one only builds the app.
  doCheck = false;

  postInstall = lib.optionalString stdenv.hostPlatform.isDarwin ''
    mkdir -p "$out/bin"
    ln -s "$out/Applications/Harness Bridge.app/Contents/MacOS/hbridge-desktop" "$out/bin/hbridge-desktop"
  '';

  # The tray icon loads libayatana-appindicator at run time.
  postFixup = lib.optionalString stdenv.hostPlatform.isLinux ''
    patchelf --add-rpath ${lib.makeLibraryPath [ libayatana-appindicator ]} "$out/bin/hbridge-desktop"
  '';

  meta = {
    description = "Menu bar switch for coding-agent providers, plus hbridge's routing page";
    license = lib.licenses.mit;
    mainProgram = "hbridge-desktop";
    platforms = lib.platforms.darwin ++ lib.platforms.linux;
  };
}
