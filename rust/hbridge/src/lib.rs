//! harness-bridge: switch coding-agent harnesses between subscriptions and API providers.
//!
//! The library holds everything the `hbridge` CLI and the desktop app share:
//! the catalog, key lookup, the per-harness adapters, shims and the routing
//! page's server.

pub mod catalog;
pub mod cli;
pub mod credentials;
pub mod error;
pub mod files;
pub mod keystore;
pub mod shims;
pub mod tools;
pub mod ui;
pub mod util;

pub use error::{Error, Result};

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

/// The built-in catalog, shared with the Python implementation.
pub const DEFAULT_CATALOG: &str = include_str!("../../../src/hbridge/default_catalog.toml");

/// The routing page, shared with the Python implementation.
pub const UI_HTML: &str = include_str!("../../../src/hbridge/ui.html");
