//! Generate the short commands: ccuse, cxuse, claude-go, codex-or, ...

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

use serde_json::Value;

use crate::catalog::Catalog;
use crate::tools::{is_adapter, self_command};
use crate::util::{is_shim, shell_join, SHIM_MARKER};
use crate::{bail, Error, Result};

pub const DEFAULT_SWITCH: [(&str, &str); 7] = [
    ("claude", "ccuse"),
    ("codex", "cxuse"),
    ("opencode", "ocuse"),
    ("kilo", "kuse"),
    ("pi", "piuse"),
    ("hermes", "huse"),
    ("copilot", "cpuse"),
];

pub fn default_switch(tool: &str) -> Option<&'static str> {
    DEFAULT_SWITCH.iter().find(|(t, _)| *t == tool).map(|(_, s)| *s)
}

pub struct Shim {
    pub name: String,
    /// Arguments after the hbridge command.
    pub args: Vec<String>,
    /// Insert `--` before "$@".
    pub passthrough_sep: bool,
}

impl Shim {
    pub fn render(&self, command: &[String]) -> String {
        let call = shell_join(&[command, &self.args[..]].concat());
        let tail = if self.passthrough_sep { " -- \"$@\"" } else { " \"$@\"" };
        format!("#!/bin/sh\n{SHIM_MARKER}\nexec {call}{tail}\n")
    }
}

fn basename(text: &str) -> String {
    Path::new(text).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| text.to_string())
}

pub fn plan(catalog: &Catalog, tools: &[String], wrap: bool) -> Vec<Shim> {
    let mut shims = Vec::new();
    for (tool, spec) in catalog.tools() {
        if !is_adapter(tool) || (!tools.is_empty() && !tools.contains(tool)) {
            continue;
        }
        let spec = spec.as_object().cloned().unwrap_or_default();
        let switch = match spec.get("switch_command") {
            Some(Value::String(s)) => (!s.is_empty()).then(|| s.clone()),
            Some(_) => None,
            None => default_switch(tool).map(String::from),
        };
        if let Some(switch) = switch {
            shims.push(Shim { name: switch, args: vec!["use".into(), tool.clone()], passthrough_sep: false });
        }
        let prefix = ["command", "binary"]
            .iter()
            .find_map(|k| spec.get(*k).and_then(Value::as_str).filter(|s| !s.is_empty()))
            .map(basename)
            .unwrap_or_else(|| tool.clone());
        let providers = catalog.tool_providers(tool).cloned().unwrap_or_default();
        for provider in providers.keys() {
            let names: Vec<String> = catalog
                .provider(provider)
                .get("shim_names")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(Value::as_str).map(String::from).collect())
                .filter(|v: &Vec<String>| !v.is_empty())
                .unwrap_or_else(|| vec![provider.clone()]);
            for name in names {
                shims.push(Shim {
                    name: format!("{prefix}-{name}"),
                    args: vec!["run".into(), tool.clone(), provider.clone()],
                    passthrough_sep: true,
                });
            }
        }
        if wrap {
            shims.push(Shim {
                name: prefix.clone(),
                args: vec!["run".into(), tool.clone(), "default".into()],
                passthrough_sep: true,
            });
        }
    }
    shims
}

pub fn install(
    catalog: &Catalog,
    directory: &Path,
    tools: &[String],
    wrap: bool,
    force: bool,
    command: Option<Vec<String>>,
) -> Result<Vec<PathBuf>> {
    let io = |e: std::io::Error| Error(format!("cannot write to {}: {e}", directory.display()));
    fs::create_dir_all(directory).map_err(io)?;
    let command = command.unwrap_or_else(|| self_command(catalog));
    let mut written = Vec::new();
    for shim in plan(catalog, tools, wrap) {
        let path = directory.join(&shim.name);
        if path.exists() && !is_shim(&path) && !force {
            bail!("{} exists and was not written by hbridge (use --force to replace it)", path.display());
        }
        fs::write(&path, shim.render(&command)).map_err(io)?;
        fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).map_err(io)?;
        written.push(path);
    }
    Ok(written)
}

pub fn uninstall(directory: &Path) -> Vec<PathBuf> {
    let mut removed = Vec::new();
    let Ok(entries) = fs::read_dir(directory) else { return removed };
    let mut paths: Vec<PathBuf> = entries.filter_map(|e| e.ok().map(|e| e.path())).collect();
    paths.sort();
    for path in paths {
        let plain_file = fs::symlink_metadata(&path).map(|m| m.file_type().is_file()).unwrap_or(false);
        if plain_file && is_shim(&path) && fs::remove_file(&path).is_ok() {
            removed.push(path);
        }
    }
    removed
}
