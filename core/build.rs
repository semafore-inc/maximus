//! Tells the core which commit it is built from, so that an app can show it: `maximus_core_revision`.
//!
//! `MAXIMUS_REVISION` names it for a build that has no git. Otherwise git is asked. Without both, it is unknown.

use std::process::Command;

fn git(words: &[&str]) -> Option<String> {
    let done = Command::new("git").args(words).output().ok()?;
    let said = String::from_utf8(done.stdout).ok()?;
    done.status.success().then(|| said.trim().to_owned())
}

/// Only what a revision can look like is passed on.
fn is_revision(text: &str) -> bool {
    !text.is_empty() && text.len() <= 64 && text.chars().all(|c| c.is_ascii_alphanumeric() || "._+-".contains(c))
}

fn main() {
    println!("cargo:rerun-if-env-changed=MAXIMUS_REVISION");
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed=src");
    // A commit changes this file of git, also in a worktree.
    if let Some(log) = git(&["rev-parse", "--path-format=absolute", "--git-path", "logs/HEAD"]) {
        println!("cargo:rerun-if-changed={log}");
    }
    let named =
        std::env::var("MAXIMUS_REVISION").ok().map(|said| said.trim().to_owned()).filter(|said| !said.is_empty());
    let found = named.or_else(|| {
        // Only if git knows this very file: the source may lie inside somebody else's repository.
        git(&["ls-files", "--error-unmatch", "build.rs"])?;
        let commit = git(&["rev-parse", "--short=12", "HEAD"])?;
        // Whether the source of the core differs from that commit.
        let changed = git(&["status", "--porcelain", "--", "."]).is_some_and(|said| !said.is_empty());
        Some(if changed { format!("{commit}+changes") } else { commit })
    });
    let revision = found.filter(|said| is_revision(said)).unwrap_or_else(|| "revision unknown".to_owned());
    println!("cargo:rustc-env=MAXIMUS_CORE_REVISION={revision}");
}
