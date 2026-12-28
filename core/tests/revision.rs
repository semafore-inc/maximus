//! The core says which revision it is, so that an app can show what it was built with.
#![allow(unsafe_code)]

use std::ffi::CStr;

use maximus_core::maximus_core_revision;

fn said() -> String {
    // SAFETY: the core returns a string that ends in a zero byte and lives as long as the program.
    unsafe { CStr::from_ptr(maximus_core_revision()) }.to_str().expect("UTF-8").to_owned()
}

#[test]
fn the_core_names_its_version_and_the_commit_it_was_built_from() {
    let said = said();
    let (version, commit) = said.split_once(' ').expect("a version, a space and a commit in brackets");
    assert_eq!(version, env!("CARGO_PKG_VERSION"));
    let commit = commit.strip_prefix('(').and_then(|c| c.strip_suffix(')')).expect("brackets");
    let (hash, changed) = commit.split_once('+').unwrap_or((commit, ""));
    assert!(changed.is_empty() || changed == "changes", "{said}");
    assert!(hash == "revision unknown" || (hash.len() == 12 && hash.chars().all(|c| c.is_ascii_hexdigit())), "{said}");
}

#[test]
fn it_is_the_same_each_time_and_needs_no_core() {
    assert_eq!(said(), said());
    assert_eq!(maximus_core_revision(), maximus_core_revision());
}

#[test]
fn a_checkout_names_the_commit_that_git_names() {
    let git =
        std::process::Command::new("git").args(["rev-parse", "HEAD"]).current_dir(env!("CARGO_MANIFEST_DIR")).output();
    let Ok(head) = git else { return };
    if !head.status.success() || option_env!("MAXIMUS_REVISION").is_some() {
        return;
    }
    // A copy of the source inside somebody else's repository names no commit: the build asks git about this very file.
    let known = std::process::Command::new("git")
        .args(["ls-files", "--error-unmatch", "build.rs"])
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .output()
        .is_ok_and(|done| done.status.success());
    if !known {
        assert!(said().ends_with("(revision unknown)"), "{}", said());
        return;
    }
    let head = String::from_utf8_lossy(&head.stdout);
    let said = said();
    let hash = &said[said.find('(').expect("bracket") + 1..][..12];
    assert!(head.starts_with(hash), "{said} is not {head}");
}
