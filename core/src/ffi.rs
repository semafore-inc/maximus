//! The C interface described in `contract/README.md` and `include/maximus_core.h`.
//!
//! No panic crosses it. After one, the core's state cannot be trusted, so that core stays stopped for good.

use std::ffi::{CStr, CString, c_char};
use std::panic::{AssertUnwindSafe, catch_unwind};

use crate::machine::Core;

/// Longest event the core reads. It has room for the most text an approval may hold. Pictures never pass through it.
const MAX_EVENT_BYTES: usize = 4 << 20;
const NOTHING: &CStr = c"[]";
/// All that a failed core still says: let go of the keys and the mouse, stop sending the screen, and start again.
const FAILED: &CStr = c"[{\"effect\":\"release_all\"},{\"effect\":\"capture\",\"on\":false},\
{\"effect\":\"bar\",\"state\":\"failed\",\"text\":\"Maximus must be restarted\"}]";

/// Makes the core fail inside. It exists in test builds only.
#[cfg(test)]
const BREAKS: &CStr = c"{\"event\":\"break\"}";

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
        (Some(maximus_core(None)), _) => FAILED.to_owned(),
        (None, _) | (_, None) => NOTHING.to_owned(),
        (Some(holder), Some(event)) => handle(holder, event, now_ms),
    };
    answer.into_raw()
}

fn handle(holder: &mut maximus_core, event: &str, now_ms: u64) -> CString {
    let Some(core) = holder.0.as_mut() else {
        return FAILED.to_owned();
    };
    let answer = catch_unwind(AssertUnwindSafe(|| {
        #[cfg(test)]
        assert!(event.as_bytes() != BREAKS.to_bytes(), "a failure on purpose");
        CString::new(core.handle(event, now_ms)).ok()
    }));
    match answer {
        Ok(Some(effects)) => effects,
        Ok(None) | Err(_) => {
            holder.0 = None;
            FAILED.to_owned()
        }
    }
}

/// The version of this core and the commit that it was built from, such as `0.1.0 (def305f1c2ab)`, with `+changes`
/// after the commit if the source differed from it, or `0.1.0 (revision unknown)`. Never null, and not to be freed.
#[unsafe(no_mangle)]
pub extern "C" fn maximus_core_revision() -> *const c_char {
    const REVISION: &CStr = match CStr::from_bytes_with_nul(
        concat!(env!("CARGO_PKG_VERSION"), " (", env!("MAXIMUS_CORE_REVISION"), ")\0").as_bytes(),
    ) {
        Ok(text) => text,
        Err(_) => c"unknown",
    };
    REVISION.as_ptr()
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

    const ANSWER: &str = concat!(
        r#"[{"effect":"release_all"},{"effect":"capture","on":false},"#,
        r#"{"effect":"bar","state":"failed","text":"Maximus must be restarted"}]"#
    );

    /// One call through the C interface.
    fn call(core: *mut maximus_core, event: &CStr) -> String {
        // SAFETY: a live core and a valid string. The answer is copied, then freed once.
        unsafe {
            let answer = maximus_core_handle(core, event.as_ptr(), 1);
            let text = CStr::from_ptr(answer).to_str().unwrap().to_owned();
            maximus_string_free(answer);
            text
        }
    }

    #[test]
    fn a_core_that_fails_says_so_and_allows_nothing_more() {
        let typed = c"{\"event\":\"typed\",\"text\":\"please\"}";
        // SAFETY: null settings are allowed, and each core is freed once.
        let (core, next) = unsafe { (maximus_core_new(std::ptr::null()), maximus_core_new(std::ptr::null())) };
        assert!(call(core, typed).contains("maximus.typed"));
        assert_eq!(call(core, BREAKS), ANSWER, "the event during which it failed");
        let too_long = CString::new(" ".repeat(MAX_EVENT_BYTES + 1)).unwrap();
        for event in [typed, c"{\"event\":\"stop\"}", c"{\"event\":\"tick\"}", c"nonsense", c"\xff", &too_long] {
            assert_eq!(call(core, event), ANSWER, "{:.40?}", event);
        }
        // A new one starts fresh, and a normal end never looks like a failure.
        assert!(call(next, typed).contains("maximus.typed"));
        assert!(!call(next, c"{\"event\":\"stop\"}").contains("failed"));
        // SAFETY: both came from `maximus_core_new`.
        unsafe {
            maximus_core_free(core);
            maximus_core_free(next);
        }
    }
}
