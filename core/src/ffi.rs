//! The C interface described in `contract/README.md` and `include/maximus_core.h`.
//!
//! No panic crosses it. After one, the core's state cannot be trusted, so that core stays stopped for good.

use std::ffi::{CStr, CString, c_char};
use std::panic::{AssertUnwindSafe, catch_unwind};

use crate::machine::Core;

/// Longest event the core reads. It has room for the most text an approval may hold. Pictures never pass through it.
const MAX_EVENT_BYTES: usize = 4 << 20;
const NOTHING: &CStr = c"[]";
/// All that a failed core still says: let go of the keys and the mouse, and stop sending the screen.
const LET_GO: &CStr = c"[{\"effect\":\"release_all\"},{\"effect\":\"capture\",\"on\":false}]";

/// A core as C sees it. `None` once it has failed.
#[allow(non_camel_case_types)]
pub struct maximus_core(Option<Core>);

/// Reads a C string. `None` when it is null, too long or not UTF-8.
///
/// # Safety
/// `text` is null or points to a string that ends in a zero byte and stays unchanged during the call.
unsafe fn read<'a>(text: *const c_char) -> Option<&'a str> {
    if text.is_null() {
        return None;
    }
    // SAFETY: not null, and the caller promises a string that ends in a zero byte.
    let bytes = unsafe { CStr::from_ptr(text) };
    bytes.to_str().ok().filter(|s| s.len() <= MAX_EVENT_BYTES)
}

/// Creates a core. Settings that are null or cannot be read leave the defaults in place.
///
/// # Safety
/// `settings_json` is null or a valid string that ends in a zero byte.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn maximus_core_new(settings_json: *const c_char) -> *mut maximus_core {
    // SAFETY: passed on from the caller.
    let settings = unsafe { read(settings_json) }.unwrap_or("null");
    let core = catch_unwind(|| Core::new(settings)).ok();
    Box::into_raw(Box::new(maximus_core(core)))
}

/// Gives the core one event and returns a JSON array of effects. Free it with `maximus_string_free`.
///
/// # Safety
/// `core` is null or came from `maximus_core_new` and is not in use elsewhere. `event_json` is null or a valid string
/// that ends in a zero byte.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn maximus_core_handle(
    core: *mut maximus_core,
    event_json: *const c_char,
    now_ms: u64,
) -> *mut c_char {
    // SAFETY: null, or a live core that only this call is using.
    let holder = unsafe { core.as_mut() };
    // SAFETY: passed on from the caller.
    let event = unsafe { read(event_json) };
    let answer = match (holder, event) {
        (None, _) | (_, None) => NOTHING.to_owned(),
        (Some(holder), Some(event)) => handle(holder, event, now_ms),
    };
    answer.into_raw()
}

fn handle(holder: &mut maximus_core, event: &str, now_ms: u64) -> CString {
    let Some(core) = holder.0.as_mut() else {
        return LET_GO.to_owned();
    };
    let answer = catch_unwind(AssertUnwindSafe(|| CString::new(core.handle(event, now_ms)).ok()));
    match answer {
        Ok(Some(effects)) => effects,
        Ok(None) | Err(_) => {
            holder.0 = None;
            LET_GO.to_owned()
        }
    }
}

/// Frees a string returned by `maximus_core_handle`. Null is fine.
///
/// # Safety
/// `s` is null or came from `maximus_core_handle` and was not freed before.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn maximus_string_free(s: *mut c_char) {
    if !s.is_null() {
        // SAFETY: it came from `CString::into_raw` and is freed once.
        drop(unsafe { CString::from_raw(s) });
    }
}

/// Frees a core. Null is fine.
///
/// # Safety
/// `core` is null or came from `maximus_core_new` and was not freed before.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn maximus_core_free(core: *mut maximus_core) {
    if !core.is_null() {
        // SAFETY: it came from `Box::into_raw` and is freed once.
        drop(unsafe { Box::from_raw(core) });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_failed_core_only_lets_go() {
        let mut holder = maximus_core(None);
        for event in [r#"{"event":"action"}"#, r#"{"event":"resume"}"#, "nonsense"] {
            let answer = handle(&mut holder, event, 1).into_string().unwrap();
            assert_eq!(answer, r#"[{"effect":"release_all"},{"effect":"capture","on":false}]"#);
        }
    }
}
