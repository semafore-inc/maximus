//! The part of Maximus that decides what may run on the person's computer.
//!
//! The core is a state machine. The app gives it an event and the time, and it answers with effects for the app to
//! carry out, in order. It has no clock, threads, network, screen or input code. The server and the model are not
//! trusted: whatever they claim, the decision here comes from the real control that the app reports.
//!
//! See `contract/README.md` for the events and effects, and `docs/safety.md` for the rules.

mod action;
mod approval;
mod apps;
mod card;
mod controls;
mod effect;
#[allow(unsafe_code)]
mod ffi;
mod harmless;
mod keys;
mod machine;
mod observed;
mod requested;
mod safety;
mod settings;
mod text;
mod words;

pub use action::{Action, Kind, Target};
pub use ffi::{maximus_core_free, maximus_core_handle, maximus_core_new, maximus_string_free};
pub use harmless::MOVES_AROUND;
pub use machine::Core;
pub use observed::Observed;
pub use safety::{Level, Verdict, judge};
pub use settings::Settings;
