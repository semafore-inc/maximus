//! The size limit at the C boundary.
#![allow(unsafe_code)]

use std::ffi::{CStr, CString};

use maximus_core::{maximus_core_free, maximus_core_handle, maximus_core_new, maximus_string_free};

#[test]
fn the_largest_reviewable_event_is_read_and_a_huge_one_is_ignored() {
    let length_of_answer = |text: String| {
        let event = CString::new(format!(r#"{{"event":"typed","text":"{text}"}}"#)).unwrap();
        // SAFETY: a live core and a valid string, each freed once.
        unsafe {
            let core = maximus_core_new(std::ptr::null());
            let answer = maximus_core_handle(core, event.as_ptr(), 1);
            let length = CStr::from_ptr(answer).to_bytes().len();
            maximus_string_free(answer);
            maximus_core_free(core);
            length
        }
    };
    // As many characters as an approval may hold, written the longest way JSON allows for one character.
    assert!(length_of_answer("\\ud83d\\ude00".repeat(200_000)) > 200_000);
    assert_eq!(length_of_answer("x".repeat(5 << 20)), 2);
}
