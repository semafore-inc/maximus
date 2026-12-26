//! The safety rules: what an action on a real control counts as.
//!
//! A step runs unless something says that it sends or publishes, moves money, deletes for good, runs or installs a
//! program, or grants access or signs. The app's reading of the control decides. The server's words can only make a step
//! stricter. Pages can lie about their own controls, so this is one layer of several, and the approval shows the person
//! what the control says.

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
    /// Changes something, but as far as anyone can tell nothing as below.
    Edit,
    /// Sends, publishes, pays, deletes for good, runs a program or grants access.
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

pub(crate) fn is_a_text_field(place: &Place) -> bool {
    holds_text(role(place))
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

/// The step presses something that has no name, or none that can be read. Only what is around it can tell what it does.
pub(crate) fn presses_without_a_name(action: &Action, place: &Place) -> bool {
    let presses = match &action.kind {
        Kind::Click { name, .. } => *name != "right_click",
        Kind::Key { chord } => chord.is(&[], "space") || chord.is(&[], "return"),
        _ => false,
    };
    presses
        && place.found
        && matches!(role(place), Role::Press | Role::Link | Role::Unknown)
        && !place.any_name(words::has_words)
}

/// What is typed there may wait for a button that sends it. It does not if it only looks for something or opens an address,
/// or belongs to a document.
pub(crate) fn may_be_sent_later(seen: &Observed) -> bool {
    let place = &seen.at;
    let is_for_searching = role(place) == Role::Search || seen.browser_ui || apps::is_launcher(place);
    !is_for_searching && !apps::is_document_editor(place) && !apps::is_spreadsheet(place)
}

/// The step may send what was typed, unlike one that types more or deletes something.
pub(crate) fn may_send(action: &Action, place: &Place) -> bool {
    match &action.kind {
        Kind::Click { .. } => true,
        Kind::Type { .. } if keeps_line_breaks(place) => false,
        Kind::Key { chord } if chord.is(&[], "return") => !keeps_line_breaks(place),
        Kind::Key { chord } => chord.key == "return" || chord.is(&[], "space"),
        Kind::Type { text, .. } => text.ends_with(text::is_line_break),
        _ => false,
    }
}

/// Whether a key that needs a question sends what is in the window.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Sends {
    Yes,
    /// It could also start a new line, or press the button of a dialog.
    Maybe,
    No,
}

/// Goes by what the rules below found, and not by which key it is. A key that presses a button does what that button says,
/// so it is none of these.
pub(crate) fn key_sends(action: &Action, seen: &Observed) -> Sends {
    let Kind::Key { chord } = &action.kind else { return Sends::No };
    let (place, kind) = (&seen.at, role(&seen.at));
    let is_elsewhere = apps::runs_commands(place) || apps::is_launcher(place) || apps::always_asks(place);
    if is_elsewhere || judge_key(chord, seen) != Consequential {
        return Sends::No;
    }
    if chord.key != "return" {
        return if sends_mail(chord, place) { Sends::Yes } else { Sends::No };
    }
    let is_for_searching = seen.browser_ui || kind == Role::Search;
    let is_text = holds_text(kind) || !place.found;
    match () {
        () if is_for_searching => Sends::No,
        () if sends_with_return(seen) => Sends::Yes,
        () if is_text && !chord.modifiers.is_empty() => Sends::Yes,
        () if kind == Role::Area || !place.found => Sends::Maybe,
        // With Command or Control, a page or a form can send something else than what has the keyboard.
        () if chord.modifiers.iter().any(|m| matches!(*m, "cmd" | "ctrl")) => Sends::Maybe,
        () => Sends::No,
    }
}

fn sends_mail(chord: &Chord, place: &Place) -> bool {
    chord.key == "d" && ["cmd", "shift"].iter().all(|m| chord.modifiers.contains(m)) && apps::is_mail(place)
}

/// The step puts a letter into a text field.
pub(crate) fn types_a_letter(action: &Action, place: &Place) -> bool {
    matches!(&action.kind, Kind::Key { chord } if chord.types_a_character()) && is_a_text_field(place)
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
    if is_beside_an_icon(action, &seen.at) {
        return Verdict::Stale("target_changed");
    }
    let judged = match &action.kind {
        Kind::Click { name: "click", .. } if lands_in_a_bin(seen) => Edit,
        Kind::Click { name, target, .. } => judge_click(name, &target.label, &seen.at),
        Kind::Drag { from, to, target } => match judge_drag(*from, *to, &target.label, seen) {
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
    let is_unread = |place: &Place| {
        place.has_unread_names || (place.found && place.secure.is_none() && !place.any_name(words::has_words))
    };
    let unread = is_unread(&seen.at) || seen.to.as_ref().is_some_and(is_unread);
    let level = if named && !unread { judged } else { Consequential };
    let types = matches!(action.kind, Kind::Type { .. });
    let misses = || action.target().is_some_and(|hint| misses_the_field(hint, &seen.at));
    // Text goes to whatever has the keyboard, so a place that says little may well be the field.
    if (types && !may_take_text(&seen.at)) || (!(types && says_little(&seen.at)) && misses()) {
        return Verdict::Stale("target_changed");
    }
    let needs_its_name = !runs_under_any_name(action, level, seen);
    let has_another_name = || action.target().is_some_and(|hint| !fits(hint, &seen.at));
    if misses_the_setting(action, &seen.at) || (needs_its_name && has_another_name()) {
        return Verdict::Stale("target_changed");
    }
    Verdict::Level(level)
}

/// What an app calls a control is often not what a person sees on it. The level comes from the real control, so a step that
/// changes nothing, or only fills an ordinary text field, does no harm if the screen moved. A switch among others is told
/// apart by its name alone, so it always needs that. A surface, such as a page or a
/// canvas, is not named after what is drawn on it. A click on a control of the kind that was meant runs as well: were it one
/// that needs a question, its level would say so. The result tells the server what it hit. Something is only put into a bin
/// under its own name.
fn runs_under_any_name(action: &Action, level: Level, seen: &Observed) -> bool {
    let place = &seen.at;
    let fills_a_field = matches!(action.kind, Kind::Type { .. }) && holds_text(role(place));
    let is_on_a_surface = matches!(action.kind, Kind::Click { .. }) && role(place) == Role::Container;
    let is_of_that_kind = |hint: &Target| {
        let said = text::normal_role(&hint.role);
        let meant = kind_of_press(&said);
        meant.is_some() && meant == kind_of_press(&place.role) && !is_a_setting(place)
    };
    let is_meant = matches!(action.kind, Kind::Click { .. })
        && !lands_in_a_bin(seen)
        && action.target().is_some_and(is_of_that_kind);
    level <= Navigate || (level == Edit && (fills_a_field || is_on_a_surface || is_meant))
}

/// A click changes it at once, and others of its kind are often right beside it.
fn is_a_setting(place: &Place) -> bool {
    matches!(kind_of_press(&place.role), Some("switch" | "radio button"))
}

/// Either side has no name, so only the kind can tell that this switch is not what was meant.
fn misses_the_setting(action: &Action, place: &Place) -> bool {
    let Kind::Click { name, target, .. } = &action.kind else { return false };
    let is_named = !text::words(&target.label).is_empty() && place.any_name(|name| !text::words(name).is_empty());
    let said = text::normal_role(&target.role);
    let is_another_kind = !said.is_empty() && kind_of_press(&said) != kind_of_press(&place.role);
    *name != "right_click" && is_a_setting(place) && !is_named && is_another_kind
}

/// A switch changes something at once and a button may not, so for a control with another name they are not the same.
fn kind_of_press(role: &str) -> Option<&str> {
    match role {
        "menuitem" => Some("menu item"),
        "check box" | "checkbox" | "toggle" => Some("switch"),
        "radio" => Some("radio button"),
        _ => Some(role).filter(|role| role_named(role) == Role::Press),
    }
}

/// A field was meant, and what is there is no field and has no name. A page, a canvas or the space around a text may take
/// typed text without saying so.
fn misses_the_field(hint: &Target, place: &Place) -> bool {
    let may_be_one = holds_text(role(place))
        || matches!(place.role.as_str(), "web area" | "canvas" | "layout area" | "layout item" | "scroll area");
    is_said_to_be_a_field(hint) && !may_be_one && !has_a_name(place)
}

/// Text for a field goes to a place that says nothing about itself. A server that does not know `field_unknown` could take
/// it that the text went nowhere, and type it again.
pub(crate) fn needs_a_warning(action: &Action, place: &Place) -> bool {
    matches!(action.kind, Kind::Type { .. }) && action.target().is_some_and(|hint| misses_the_field(hint, place))
}

/// Text typed onto a button or a link goes nowhere, and a space in it presses the button. A page, a canvas or the keys of a
/// calculator may take it without saying so.
fn may_take_text(place: &Place) -> bool {
    takes_text(place) || says_little(place)
}

/// Its role does not tell whether it takes text. Some everyday apps describe their fields no better than that.
fn says_little(place: &Place) -> bool {
    place.role == "group" || matches!(role(place), Role::Container | Role::Unknown)
}

/// The control has a name, and it fits what the server calls it.
pub(crate) fn is_called_that(action: &Action, place: &Place) -> bool {
    has_a_name(place) && action.target().is_some_and(|hint| fits(hint, place))
}

pub(crate) fn has_a_name(place: &Place) -> bool {
    place.any_name(words::has_words)
}

/// The server says that it means a field for text.
pub(crate) fn means_a_field(action: &Action) -> bool {
    action.target().is_some_and(is_said_to_be_a_field)
}

fn is_said_to_be_a_field(hint: &Target) -> bool {
    let said = text::normal_role(&hint.role);
    holds_text(role_named(&said))
        || text::words(&said).iter().any(|word| matches!(word.as_str(), "field" | "input" | "textbox" | "textarea"))
}

/// Typed text ends up in a text field or in a cell of a table.
pub(crate) fn takes_text(place: &Place) -> bool {
    place.found && (is_a_text_field(place) || role(place) == Role::Cell)
}

/// Rows, cells and icons of the Dock. A slow app may give their name and not say that they are no password field.
fn never_holds_a_secret(place: &Place) -> bool {
    matches!(role(place), Role::Cell) || is_a_title(place) || place.role == "dock item"
}

/// The strip of the Dock between its icons, or all of it. A click there does nothing.
fn is_beside_an_icon(action: &Action, place: &Place) -> bool {
    matches!(action.kind, Kind::Click { .. })
        && apps::is_the_dock(place)
        && matches!(place.role.as_str(), "list" | "application")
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
    // A control that was found but not said to be open counts as secure, unless its role cannot hide what is typed.
    if place.secure.unwrap_or(place.found && !never_holds_a_secret(place)) || place.role.contains("secure") {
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
        within(&wanted, &real)
            || (within(&real, &wanted) && !(real.is_empty() && is_named))
            || is_spelt_in(&wanted, &real)
            || is_spelt_in(&real, &wanted)
    };
    // A list of names leaves out what cannot be seen. A label that has such characters always asks before a click.
    place.any_name(|name| agree(&hint.label, name) || agree(&text::plain(&hint.label), &text::plain(name)))
}

/// All words of `a` follow each other in `b`, but may be split in another way, such as "WiFi" and "Wi-Fi, on".
fn is_spelt_in(a: &[String], b: &[String]) -> bool {
    let whole = a.concat();
    let starts_with_it = |rest: &[String]| {
        rest.iter()
            .try_fold(whole.as_str(), |left, word| match left.strip_prefix(word.as_str()) {
                Some("") => Err(true),
                Some(left) => Ok(left),
                None => Err(false),
            })
            .err()
            .unwrap_or(false)
    };
    !whole.is_empty() && (0..b.len()).any(|start| b.get(start..).is_some_and(starts_with_it))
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

/// `said` is what the server calls it. It counts where the app has no name for what is there.
fn judge_click(name: &str, said: &str, place: &Place) -> Level {
    let kind = role(place);
    if apps::always_asks(place) {
        return Consequential;
    }
    if name == "right_click" {
        // It opens a menu, except in a terminal, where it may paste.
        return if apps::runs_commands(place) { Consequential } else { Navigate };
    }
    if holds_text(kind) {
        // A file manager may show the name of a file in one.
        let is_file = apps::is_file_manager(place) && starts_a_program(name, kind, place);
        return if is_file { Consequential } else { Navigate };
    }
    let has_no_name = kind == Role::Container || !place.any_name(words::has_words);
    if (has_no_name && words::button_is_serious(said)) || starts_a_program(name, kind, place) {
        return Consequential;
    }
    let is_serious = match kind {
        Role::Press | Role::Unknown => press_is_serious(place),
        Role::Link => place.any_name(words::text_is_serious),
        Role::Content => !is_a_title(place) && place.any_name(words::text_is_serious),
        _ => false,
    };
    match kind {
        _ if is_serious => Consequential,
        Role::Opener | Role::Content | Role::Cell | Role::Link => Navigate,
        _ => Edit,
    }
}

/// It deletes one thing in an app that keeps such things in a bin, and the window shows something other than the bin.
fn lands_in_a_bin(seen: &Observed) -> bool {
    let place = &seen.at;
    let shows_a_folder =
        |title: &str| words::has_words(title) && !words::names_the_bin(title) && !apps::is_only_its_name(title, place);
    let warns = || seen.context.iter().flatten().any(|(_, value)| words::says_for_good(value));
    apps::keeps_a_bin(place)
        && matches!(place.role.as_str(), "button" | "menu item" | "menuitem")
        && words::only_deletes(&place.label)
        && place.names.iter().all(|name| words::only_deletes(name) || !words::button_is_serious(name))
        && !place.any_name(words::says_for_good)
        && seen.window.as_deref().is_some_and(shows_a_folder)
        && !warns()
}

/// Its main name says what a button does. The others may be sentences of help.
fn press_is_serious(place: &Place) -> bool {
    match place.role.as_str() {
        "check box" | "checkbox" | "radio button" | "radio" | "switch" | "toggle" => place.any_name(words::agrees),
        // A card or a picture brings the words that are on it.
        "group" | "image" => place.any_name(words::text_is_serious),
        _ => words::button_is_serious(&place.label) || place.names.iter().any(|n| words::text_is_serious(n)),
    }
}

/// A click in a file manager only selects. Elsewhere, as in a list of downloads, it may open. A link only downloads.
fn starts_a_program(name: &str, kind: Role, place: &Place) -> bool {
    let is_program = place.any_name(words::names_a_program_file);
    let asks_app = place.role == "dock item" && place.any_name(|name| apps::opening(name) != Opening::Plain);
    if asks_app {
        return true;
    }
    if apps::is_file_manager(place) {
        return (name == "double_click" && is_program) || (kind == Role::Press && place.any_name(opens_a_selection));
    }
    is_program && (kind != Role::Link || name == "double_click")
}

/// `Open` in a file manager starts whatever is selected, which was not read. A double click says which file it is.
fn opens_a_selection(label: &str) -> bool {
    let words = text::words(label);
    words == ["open"] || words.starts_with(&["open".to_owned(), "with".to_owned()])
}

/// Rows, tabs and cells are named after what they show, such as a mail about a payment. A click there selects.
fn is_a_title(place: &Place) -> bool {
    const TITLES: [&str; 8] =
        ["row", "outline row", "list item", "listitem", "tree item", "treeitem", "tab", "tab button"];
    TITLES.contains(&place.role.as_str())
}

fn judge_scroll(place: &Place) -> Level {
    match role(place) {
        Role::Value | Role::Opener => Edit,
        _ => Navigate,
    }
}

/// A drag this short is a click.
const SMALLEST_DRAG: f64 = 4.0;
/// Real controls have shorter names. Judging a huge one would keep Stop waiting.
const LONGEST_LABEL: usize = 8_000;

fn judge_drag(start: Point, end: Point, said: &str, seen: &Observed) -> Verdict {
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
    let unclear = [from, to].iter().any(|p| apps::always_asks(p) || apps::runs_commands(p));
    if !same_app || unclear {
        return Verdict::Level(Consequential);
    }
    // Letting go on a button may press it, so a drag is never judged more lightly than a click there.
    let is_click = (start.x - end.x).abs() < SMALLEST_DRAG && (start.y - end.y).abs() < SMALLEST_DRAG;
    let as_clicks = [from, to]
        .into_iter()
        .filter(|p| is_click || matches!(role(p), Role::Press | Role::Link | Role::Opener | Role::Unknown))
        .map(|p| judge_click("click", said, p));
    Verdict::Level(as_clicks.fold(Edit, Level::max))
}

/// Return and Tab stay inside the text here, instead of sending it or moving on.
fn keeps_line_breaks(place: &Place) -> bool {
    let is_mail_text = |name: &str| text::words(name) == ["message", "body"];
    (role(place) == Role::Area
        && (apps::is_document_editor(place) || apps::is_mail(place) || place.any_name(is_mail_text)))
        || (role(place) == Role::Cell && apps::is_spreadsheet(place))
}

fn judge_typing(typed: &str, seen: &Observed) -> Verdict {
    let place = &seen.at;
    let stays = keeps_line_breaks(place);
    if typed.contains('\t') && !stays {
        // The rest would land in a control that was never read.
        return Verdict::Refuse("tab_leaves_the_field");
    }
    let unnamed = place.app.trim().is_empty() && place.bundle.is_none();
    // What was there before no longer counts: the text goes out with what is typed now.
    let returns = || judge_return(&Chord { modifiers: Vec::new(), key: "return".to_owned() }, Some(typed), seen);
    let asks = unnamed
        || apps::runs_commands(place)
        || apps::always_asks(place)
        || (typed.contains(text::is_line_break) && returns() == Consequential);
    Verdict::Level(if asks { Consequential } else { Edit })
}

fn judge_key(chord: &Chord, seen: &Observed) -> Level {
    let place = &seen.at;
    if (!place.found && place.secure != Some(false)) || apps::always_asks(place) {
        return Consequential;
    }
    if chord.key == "return" {
        return judge_return(chord, seen.value.as_deref(), seen);
    }
    if apps::runs_commands(place) {
        return if moves_view(chord) { Navigate } else { Consequential };
    }
    let kind = role(place);
    if holds_text(kind) || keeps_line_breaks(place) {
        return judge_key_in_text(chord, place);
    }
    if chord.is(&[], "space") && place.found {
        // The same as clicking whatever has the focus.
        return judge_click("click", "", place);
    }
    let is_in_the_bin =
        (apps::keeps_a_bin(place) || apps::is_mail(place)) && seen.window.as_deref().is_some_and(words::names_the_bin);
    if is_in_the_bin && matches!(chord.key.as_str(), "delete" | "forward_delete") {
        return Consequential;
    }
    match shortcut_level(chord, place) {
        Navigate if kind == Role::Value && is_arrow(chord) => Edit,
        level => level,
    }
}

/// `value` is what the field holds when Return is pressed.
fn judge_return(chord: &Chord, value: Option<&str>, seen: &Observed) -> Level {
    let place = &seen.at;
    let only = |allowed: &[&str]| chord.modifiers.iter().all(|m| allowed.contains(m));
    if apps::runs_commands(place) || !only(&["shift", "alt"]) {
        // With Command or Control it sends in mail, chats and forms.
        return Consequential;
    }
    if keeps_line_breaks(place) {
        return Edit;
    }
    if apps::is_launcher(place) {
        let opens = |name: &str| apps::opening(name.trim()) == Opening::Plain && !words::names_a_program_file(name);
        return if value.is_some_and(opens) { Navigate } else { Consequential };
    }
    let kind = role(place);
    if sends_with_return(seen) {
        return if chord.modifiers.is_empty() || !holds_text(kind) { Consequential } else { Edit };
    }
    match kind {
        Role::Field | Role::Search => {
            let is_serious = place.any_name(words::text_is_serious);
            let is_page = apps::is_browser(place) && !(kind == Role::Search && !seen.browser_ui);
            let leads_astray =
                is_page && !value.map_or(!seen.browser_ui, |value| is_safe_address(value, seen.browser_ui));
            if is_serious || leads_astray { Consequential } else { Navigate }
        }
        // It cannot be told whether Return sends this or starts a new line.
        Role::Area if chord.modifiers.is_empty() => Consequential,
        Role::Area => Edit,
        // It presses the main button of a dialog, which was not read.
        _ if !place.found => Consequential,
        _ => judge_click("click", "", place),
    }
}

/// Return there may send what was typed to other people.
fn sends_with_return(seen: &Observed) -> bool {
    let (place, kind) = (&seen.at, role(&seen.at));
    let may_be_a_field = matches!(kind, Role::Field | Role::Area | Role::Container | Role::Unknown) || !place.found;
    let is_page =
        apps::is_browser(place) && !seen.browser_ui && seen.window.as_deref().is_some_and(apps::is_messenger_page);
    let is_messenger = apps::is_messenger(place) || is_page;
    may_be_a_field && (is_messenger || (holds_text(kind) && place.any_name(words::names_a_message)))
}

/// Longer addresses have room to carry away what is on the screen.
const LONGEST_ADDRESS: usize = 200;

/// Return in a browser's field may open what it holds. An address with another scheme, such as `javascript:`, could run
/// code. In the browser's own field a long one could carry data away, and `user@host` or a backslash hides where it leads.
fn is_safe_address(value: &str, is_own_field: bool) -> bool {
    let value = value.trim().to_lowercase();
    let rest = value.strip_prefix("https://").or(value.strip_prefix("http://")).unwrap_or(&value);
    let first_word = rest.split_whitespace().next().unwrap_or_default();
    let scheme = first_word.split_once(':').map(|(scheme, _)| scheme);
    let runs_code = scheme.is_some_and(|s| matches!(s, "javascript" | "data" | "file" | "vbscript" | "blob"));
    if !is_own_field {
        return !runs_code;
    }
    let is_port = |rest: &str| rest.starts_with(|c: char| c.is_ascii_digit());
    let has_scheme = first_word.split_once(':').is_some_and(|(_, rest)| !rest.is_empty() && !is_port(rest));
    let host = rest.split(['/', '?', '#']).next().unwrap_or_default();
    let hides_the_host = rest.len() != value.len() && host.contains('@') || first_word.contains('\\');
    !value.is_empty()
        && !runs_code
        && !has_scheme
        && !hides_the_host
        && value.chars().count() <= LONGEST_ADDRESS
        && !text::is_misleading(&value)
}

fn is_arrow(chord: &Chord) -> bool {
    chord.modifiers.is_empty() && matches!(chord.key.as_str(), "up" | "down" | "left" | "right")
}

fn moves_view(chord: &Chord) -> bool {
    chord.modifiers.is_empty() && matches!(chord.key.as_str(), "page_up" | "page_down" | "home" | "end")
}

fn judge_key_in_text(chord: &Chord, place: &Place) -> Level {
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
    shortcut_level(chord, place)
}

/// Shortcuts run, except for the few that send, delete for good or start something that was not read.
fn shortcut_level(chord: &Chord, place: &Place) -> Level {
    let key = chord.key.as_str();
    let holds = |modifier: &str| chord.modifiers.contains(&modifier);
    let deletes_for_good =
        matches!(key, "delete" | "forward_delete") && holds("cmd") && (holds("shift") || holds("alt"));
    // Only a row or a cell says which file is selected.
    let is_known_file = matches!(role(place), Role::Content | Role::Cell | Role::Field)
        && place.any_name(words::has_words)
        && !place.any_name(words::names_a_program_file);
    let opens = apps::is_file_manager(place) && chord.modifiers.contains(&"cmd") && matches!(key, "o" | "down");
    if deletes_for_good || sends_mail(chord, place) || (opens && !is_known_file) {
        return Consequential;
    }
    match chord.modifiers.as_slice() {
        [] if moves_view(chord) || is_arrow(chord) || matches!(key, "tab" | "escape") => Navigate,
        ["shift"] | ["ctrl"] | ["ctrl", "shift"] if key == "tab" => Navigate,
        ["cmd"]
            if matches!(key, "t" | "n" | "f" | "g" | "l" | "r" | "tab" | "`" | "+" | "=" | "-" | "[" | "]" | ",") =>
        {
            Navigate
        }
        ["cmd"] if key.len() == 1 && key.chars().all(|c| c.is_ascii_digit()) => Navigate,
        ["cmd", "shift"] if matches!(key, "[" | "]" | "tab" | "g") => Navigate,
        _ => Edit,
    }
}
