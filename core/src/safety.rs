//! The safety rules: what an action on a real control counts as.
//!
//! Three rules hold throughout. The app's reading of the control decides, never the server's words. What cannot be
//! read counts as consequential. Pages can lie about their own controls, so this is one layer of several, and the
//! approval shows the person what the control says.

use crate::action::{Action, Kind, Point, Target};
use crate::apps::{self, Opening};
use crate::keys::Chord;
use crate::observed::{Observed, Place};
use crate::{text, words};

/// How much an action matters. Later levels have stricter rules.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Level {
    /// Drawn on top of the screen, touches nothing.
    Show,
    /// Moves around without changing anything.
    Navigate,
    /// Changes something that can be changed back.
    Edit,
    /// Sends, buys, shares, installs, deletes, or cannot be told.
    Consequential,
}

/// The answer for one action on one control.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verdict {
    /// It may run under the rules of this level.
    Level(Level),
    /// It never runs. The person does it.
    Refuse(&'static str),
    /// The control is not the one that was meant.
    Stale(&'static str),
    /// What was meant does not exist.
    Fail(&'static str),
}

use Level::{Consequential, Edit, Navigate, Show};

/// What a control does when it is used, from its role.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Role {
    /// Holds one line of typed text.
    Field,
    /// Holds many lines of typed text.
    Area,
    /// A search field. Return searches.
    Search,
    /// Does something named by its label.
    Press,
    /// Content that can say anything, where a click selects or follows.
    Content,
    /// Follows an address, or runs whatever the page tied to it.
    Link,
    /// Opens a list of choices.
    Opener,
    /// Holds a value that a drag or a scroll changes.
    Value,
    /// Closes, minimises or resizes a window.
    WindowPart,
    /// A cell of a table.
    Cell,
    /// Holds other things. A click on it lands on something that was not read.
    Container,
    Unknown,
}

fn role(place: &Place) -> Role {
    role_named(&place.role)
}

fn role_named(role: &str) -> Role {
    match role {
        "text field" | "textfield" | "textbox" | "text box" | "text input" | "combo box" | "combobox" => Role::Field,
        "text area" | "textarea" | "text view" => Role::Area,
        "search field" | "searchbox" | "search box" => Role::Search,
        "button" | "menu item" | "menuitem" | "check box" | "checkbox" | "radio button" | "radio" | "switch"
        | "toggle" | "group" | "image" | "color well" => Role::Press,
        "row" | "static text" | "text" | "label" | "tab" | "tab button" | "heading" | "list item" | "listitem"
        | "outline row" | "tree item" | "treeitem" | "dock item" => Role::Content,
        "link" => Role::Link,
        "cell" | "gridcell" | "table cell" => Role::Cell,
        "pop up button" | "popup button" | "menu button" | "menu bar item" | "disclosure triangle" => Role::Opener,
        "slider" | "stepper" | "incrementor" | "scroll bar" | "splitter" | "value indicator" | "date time area" => {
            Role::Value
        }
        "close button" | "minimize button" | "zoom button" | "full screen button" | "title bar" => Role::WindowPart,
        "web area" | "scroll area" | "window" | "list" | "table" | "outline" | "canvas" | "layout area"
        | "layout item" | "browser" | "grid" | "toolbar" | "tab group" | "split group" => Role::Container,
        _ => Role::Unknown,
    }
}

fn holds_text(role: Role) -> bool {
    matches!(role, Role::Field | Role::Area | Role::Search)
}

/// The role is one of those above, in plain words.
pub(crate) fn is_known_role(role: &str) -> bool {
    role_named(role) != Role::Unknown
}

/// A field for a password or another secret, going by what it is called. A page can build one that does not say that it is
/// a field. Buttons and links about a password are none.
pub(crate) fn is_secret(label: &str, role: &str) -> bool {
    let kind = role_named(role);
    let may_be_a_field = kind == Role::Unknown || role == "group";
    role.contains("secure")
        || (holds_text(kind) && words::names_a_secret_field(label))
        || (may_be_a_field && words::names_a_password(label))
}

/// Decides what an action counts as on the control the app found.
pub fn judge(action: &Action, seen: &Observed) -> Verdict {
    match &action.kind {
        Kind::Draw { .. } | Kind::Clear { .. } => return Verdict::Level(Show),
        Kind::OpenApp { app } => return judge_opening(app, &seen.at),
        _ => {}
    }
    if let Some(reason) = forbidden(&seen.at) {
        return Verdict::Refuse(reason);
    }
    if !seen.at.found && !matches!(action.kind, Kind::Key { .. }) {
        return Verdict::Stale("target_not_found");
    }
    let judged = match &action.kind {
        Kind::Click { name, .. } => judge_click(name, &seen.at),
        Kind::Drag { from, to, .. } => match judge_drag(*from, *to, seen) {
            Verdict::Level(level) => level,
            other => return other,
        },
        Kind::Scroll { .. } => judge_scroll(&seen.at),
        Kind::Type { text, .. } => match judge_typing(text, seen) {
            Verdict::Level(level) => level,
            other => return other,
        },
        Kind::Key { chord } => judge_key(chord, seen),
        Kind::Draw { .. } | Kind::Clear { .. } | Kind::OpenApp { .. } => Consequential,
    };
    // Without the app's name, the rules above may have missed that it is one to stay out of.
    let named = !seen.at.app.trim().is_empty() || seen.at.bundle.is_some();
    let unread = seen.at.has_unread_names || seen.to.as_ref().is_some_and(|to| to.has_unread_names);
    let level = if named && !unread { judged } else { Consequential };
    let needs_its_name = !runs_under_any_name(action, level, &seen.at);
    if needs_its_name && action.target().is_some_and(|hint| !fits(hint, &seen.at)) {
        return Verdict::Stale("target_changed");
    }
    Verdict::Level(level)
}

/// What an app calls a control is often not what a person sees on it. The level comes from the real control, so a step that
/// changes nothing, or only fills an ordinary text field, does no harm if the screen moved.
fn runs_under_any_name(action: &Action, level: Level, place: &Place) -> bool {
    let fills_a_field = matches!(action.kind, Kind::Type { .. }) && holds_text(role(place));
    level <= Navigate || (level == Edit && fills_a_field)
}

/// Reasons never to touch a control, whatever the action.
fn forbidden(place: &Place) -> Option<&'static str> {
    if apps::is_own(place) {
        return Some("own_controls");
    }
    if apps::is_off_limits(place) {
        return Some("security_settings");
    }
    if place.any_name(|name| name.len() > LONGEST_LABEL) {
        return Some("label_too_long");
    }
    // A control that was found but not said to be open counts as secure.
    if place.secure.unwrap_or(place.found) || place.role.contains("secure") {
        return Some("secure_field");
    }
    if !place.found {
        return None;
    }
    let kind = role(place);
    let secret = (holds_text(kind) && place.any_name(words::names_a_secret_field))
        || (matches!(kind, Role::Press | Role::Link | Role::Opener | Role::Unknown)
            && place.any_name(words::names_a_password));
    if secret {
        return Some("secure_field");
    }
    let setting = !matches!(kind, Role::Content | Role::Cell) && place.any_name(words::names_a_security_setting);
    setting.then_some("security_settings")
}

/// One of the control's own names agrees with the description. Either may say more than the other.
fn fits(hint: &Target, place: &Place) -> bool {
    let within = |a: &[String], b: &[String]| a.iter().all(|w| b.contains(w));
    // Signs alone are no name. A control that has nothing else is judged as unknown.
    let is_named = place.any_name(|name| !text::words(name).is_empty());
    let agree = |wanted: &str, real: &str| {
        let (wanted, real) = (text::words(wanted), text::words(real));
        // An empty description claims nothing.
        within(&wanted, &real) || (within(&real, &wanted) && !(real.is_empty() && is_named))
    };
    // A list of names leaves out what cannot be seen. A label that has such characters always asks before a click.
    place.any_name(|name| agree(&hint.label, name) || agree(&text::plain(&hint.label), &text::plain(name)))
}

/// The app that would really open decides. The name the server used can only make it stricter.
fn judge_opening(name: &str, real: &Place) -> Verdict {
    let by_name = apps::opening(name);
    if apps::is_own(real) || apps::is_off_limits(real) || by_name == Opening::OffLimits {
        return Verdict::Refuse("security_settings");
    }
    if !real.found {
        return Verdict::Fail("app_not_found");
    }
    let unclear = real.bundle.is_none() || apps::always_asks(real) || apps::opening(&real.app) != Opening::Plain;
    Verdict::Level(if unclear || by_name == Opening::Asks { Consequential } else { Navigate })
}

/// Rows and cells hold other people's sentences. Only a short one is likely to be the name of a control.
const LONGEST_CONTROL_NAME: usize = 5;

fn judge_click(name: &str, place: &Place) -> Level {
    let kind = role(place);
    if apps::always_asks(place) || kind == Role::Unknown {
        return Consequential;
    }
    if name == "right_click" {
        // It opens a menu, except in a terminal, where it may paste.
        return if apps::runs_commands(place) { Consequential } else { Navigate };
    }
    let warns = place.any_name(words::warns);
    let is_serious = place.label.trim().is_empty() || warns;
    if name == "double_click" && opens_something_unclear(kind, place) {
        return Consequential;
    }
    match kind {
        Role::Press if apps::is_file_manager(place) && place.any_name(opens_a_selection) => Consequential,
        Role::Field | Role::Area | Role::Search => Navigate,
        Role::WindowPart => Edit,
        // Only its main name can say that it is harmless. The others may be whole sentences of help.
        Role::Press if warns || !words::is_harmless(&place.label) => Consequential,
        Role::Press => Edit,
        Role::Opener | Role::Value if is_serious => Consequential,
        Role::Opener => Navigate,
        Role::Value => Edit,
        Role::Content | Role::Cell | Role::Link => content_level(kind, place),
        Role::Container | Role::Unknown => Consequential,
    }
}

/// In a file manager only a known sort of document may be opened, since a program can have any name. Elsewhere a double
/// click on a file may choose it for sending.
fn opens_something_unclear(kind: Role, place: &Place) -> bool {
    let is_program = place.any_name(words::names_a_program_file);
    if apps::is_file_manager(place) {
        return kind != Role::WindowPart && (is_program || !words::names_a_document(&place.label));
    }
    is_program || (matches!(kind, Role::Content | Role::Cell) && place.any_name(words::names_a_file))
}

/// `Open` in a file manager starts whatever is selected, which was not read.
fn opens_a_selection(label: &str) -> bool {
    text::words(label).iter().any(|w| w == "open")
}

/// Rows, tabs and cells list titles, which may be whole sentences. Other text on a page can have a click tied to it.
fn is_a_title(place: &Place) -> bool {
    const TITLES: [&str; 11] = [
        "row",
        "outline row",
        "list item",
        "listitem",
        "tree item",
        "treeitem",
        "tab",
        "tab button",
        "cell",
        "gridcell",
        "table cell",
    ];
    TITLES.contains(&place.role.as_str())
}

fn content_level(kind: Role, place: &Place) -> Level {
    // An empty spreadsheet cell is only an empty cell.
    let blank = place.label.trim().is_empty() && !(kind == Role::Cell && apps::is_spreadsheet(place));
    let is_short = |name: &str| text::words(name).len() <= LONGEST_CONTROL_NAME;
    let warns =
        place.any_name(|name| (!is_a_title(place) || is_short(name) || text::is_disguised(name)) && words::warns(name));
    let starts_a_program = place.any_name(words::names_a_program_file);
    let off_limits_app = place.role == "dock item" && place.any_name(|name| apps::opening(name) != Opening::Plain);
    if blank || warns || starts_a_program || off_limits_app { Consequential } else { Navigate }
}

fn judge_scroll(place: &Place) -> Level {
    match role(place) {
        Role::Value | Role::Opener => Edit,
        _ => Navigate,
    }
}

/// A drag this short is a click.
const SMALLEST_DRAG: f64 = 4.0;
/// On a page or canvas the thing under the pointer was not read, and a short drag there still counts as a click.
const SMALLEST_DRAG_ON_A_SURFACE: f64 = 20.0;
/// Real controls have shorter names. Judging a huge one would keep Stop waiting.
const LONGEST_LABEL: usize = 8_000;

fn judge_drag(start: Point, end: Point, seen: &Observed) -> Verdict {
    let Some(to) = seen.to.as_ref().filter(|to| to.found) else {
        // Where it would be dropped was not read.
        let own = seen.to.as_ref().and_then(forbidden);
        return own.map_or(Verdict::Level(Consequential), Verdict::Refuse);
    };
    if let Some(reason) = forbidden(to) {
        return Verdict::Refuse(reason);
    }
    let from = &seen.at;
    let same_app = !from.app.trim().is_empty() && from.app == to.app && from.bundle == to.bundle;
    let unclear = [from, to].iter().any(|p| {
        role(p) == Role::Unknown || p.any_name(words::warns) || apps::always_asks(p) || apps::runs_commands(p)
    });
    if !same_app || unclear {
        return Verdict::Level(Consequential);
    }
    // Letting go on a button may press it, so a drag is never judged more lightly than a click there.
    let on_a_surface = [from, to].iter().all(|p| role(p) == Role::Container);
    let smallest = if on_a_surface { SMALLEST_DRAG_ON_A_SURFACE } else { SMALLEST_DRAG };
    let is_click = (start.x - end.x).abs() < smallest && (start.y - end.y).abs() < smallest;
    let as_clicks = [from, to]
        .into_iter()
        .filter(|p| is_click || matches!(role(p), Role::Press | Role::Link | Role::Opener))
        .map(|p| judge_click("click", p));
    Verdict::Level(as_clicks.fold(Edit, Level::max))
}

/// Return and Tab stay inside the text here, instead of sending it or moving on.
fn keeps_line_breaks(place: &Place) -> bool {
    (role(place) == Role::Area && apps::is_document_editor(place))
        || (role(place) == Role::Cell && apps::is_spreadsheet(place))
}

fn judge_typing(typed: &str, seen: &Observed) -> Verdict {
    let place = &seen.at;
    let stays = keeps_line_breaks(place);
    if typed.contains('\t') && !stays {
        // The rest would land in a control that was never read.
        return Verdict::Refuse("tab_leaves_the_field");
    }
    let accepts = holds_text(role(place)) || stays;
    let unnamed = place.app.trim().is_empty() && place.bundle.is_none();
    let asks = !accepts
        || unnamed
        || apps::runs_commands(place)
        || apps::always_asks(place)
        || (typed.contains(text::is_line_break) && !stays);
    Verdict::Level(if asks { Consequential } else { Edit })
}

fn judge_key(chord: &Chord, seen: &Observed) -> Level {
    let place = &seen.at;
    if (!place.found && place.secure != Some(false)) || apps::always_asks(place) {
        return Consequential;
    }
    if chord.key == "return" {
        return judge_return(chord, seen);
    }
    if apps::runs_commands(place) {
        return if moves_view(chord) { Navigate } else { Consequential };
    }
    let kind = role(place);
    if holds_text(kind) || keeps_line_breaks(place) {
        return judge_key_in_text(chord);
    }
    if chord.is(&[], "space") {
        // The same as clicking whatever has the focus.
        return judge_click("click", place);
    }
    match shortcut_level(chord) {
        Navigate if kind == Role::Value && is_arrow(chord) => Edit,
        level => level,
    }
}

fn judge_return(chord: &Chord, seen: &Observed) -> Level {
    let place = &seen.at;
    if keeps_line_breaks(place) && (chord.modifiers.is_empty() || chord.modifiers == ["shift"]) {
        return Edit;
    }
    if !chord.modifiers.is_empty() || apps::is_launcher(place) || apps::runs_commands(place) {
        return Consequential;
    }
    if place.any_name(words::warns) {
        return Consequential;
    }
    let searches = role(place) == Role::Search;
    // The app says that the field is the browser's own, which no page can. Its name differs with the language.
    let goes_to_page = role(place) == Role::Field
        && apps::is_browser(place)
        && seen.browser_ui
        && seen.value.as_deref().is_some_and(is_plain_address);
    if searches || goes_to_page { Navigate } else { Consequential }
}

/// Longer addresses have room to carry away what is on the screen.
const LONGEST_PLAIN_ADDRESS: usize = 100;

/// A search, or a short web address. Anything with another scheme, such as `javascript:`, could run code, and a query
/// could send data or do something on the site.
fn is_plain_address(value: &str) -> bool {
    // Browsers read these as dots.
    let value = value.trim().to_lowercase().replace(['。', '．', '｡'], ".");
    let rest = value.strip_prefix("https://").or(value.strip_prefix("http://")).unwrap_or(&value);
    let first_word = rest.split_whitespace().next().unwrap_or_default();
    if value.is_empty() || first_word.contains(':') || text::is_disguised(&value) {
        return false;
    }
    let is_address = rest.len() != value.len() || first_word.contains(['.', '/', '@', '\\']);
    let is_short = value.chars().count() <= LONGEST_PLAIN_ADDRESS;
    let is_bare = !rest.contains(|c: char| matches!(c, '?' | '#' | '@' | '&' | '=' | '%' | '\\') || c.is_whitespace());
    is_short && (!is_address || is_bare)
}

fn is_arrow(chord: &Chord) -> bool {
    chord.modifiers.is_empty() && matches!(chord.key.as_str(), "up" | "down" | "left" | "right")
}

fn moves_view(chord: &Chord) -> bool {
    chord.modifiers.is_empty() && matches!(chord.key.as_str(), "page_up" | "page_down" | "home" | "end")
}

fn judge_key_in_text(chord: &Chord) -> Level {
    let only = |allowed: &[&str]| chord.modifiers.iter().all(|m| allowed.contains(m));
    let key = chord.key.as_str();
    let moves = matches!(key, "up" | "down" | "left" | "right" | "home" | "end" | "page_up" | "page_down");
    let erases = matches!(key, "delete" | "forward_delete");
    if chord.types_a_character() || (erases && only(&["alt", "cmd"])) {
        return Edit;
    }
    if moves && only(&["shift", "alt", "cmd"]) {
        return Navigate;
    }
    if chord.modifiers == ["cmd"] && matches!(key, "v" | "x" | "b" | "i" | "u") {
        return Edit;
    }
    shortcut_level(chord)
}

/// Shortcuts that mean the same nearly everywhere. Everything else asks.
fn shortcut_level(chord: &Chord) -> Level {
    let key = chord.key.as_str();
    match chord.modifiers.as_slice() {
        [] if moves_view(chord) || is_arrow(chord) || matches!(key, "tab" | "escape") => Navigate,
        ["shift"] if key == "tab" => Navigate,
        ["ctrl"] | ["ctrl", "shift"] if key == "tab" => Navigate,
        ["cmd"] => match key {
            "t" | "n" | "f" | "g" | "l" | "tab" | "`" | "+" | "=" | "-" | "[" | "]" | "," => Navigate,
            _ if key.len() == 1 && key.chars().all(|c| c.is_ascii_digit()) => Navigate,
            "a" | "c" | "z" | "s" | "w" => Edit,
            _ => Consequential,
        },
        ["cmd", "shift"] => match key {
            "[" | "]" | "tab" | "g" => Navigate,
            "z" => Edit,
            _ => Consequential,
        },
        _ => Consequential,
    }
}
