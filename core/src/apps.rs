//! Apps that need their own rule. A bundle identifier is preferred, because names change with the language.

use crate::observed::Place;
use crate::text;

struct Family {
    names: &'static [&'static str],
    bundles: &'static [&'static str],
}

const OWN: Family = Family { names: &["maximus"], bundles: &["maximus"] };

/// Security settings, sign-in prompts and password managers.
const OFF_LIMITS: Family = Family {
    names: &[
        "system settings",
        "system preferences",
        "systemeinstellungen",
        "réglages système",
        "ajustes del sistema",
        "impostazioni di sistema",
        "ajustes do sistema",
        "definições do sistema",
        "systeeminstellingen",
        "システム設定",
        "系统设置",
        "系統設定",
        "시스템 설정",
        "системные настройки",
        "keychain access",
        "passwords",
        "securityagent",
        "coreauthd",
        "coreservicesuiagent",
        "loginwindow",
        "universalaccessauthwarn",
        "tccd",
        "screensaverengine",
        "touch id",
        "windows security",
        "credential manager",
        "user account control",
        "consent",
        "settings",
        "1password",
        "bitwarden",
        "lastpass",
        "dashlane",
        "keepassxc",
        "keepass",
        "enpass",
        "proton pass",
        "strongbox",
        "nordpass",
        "roboform",
        "keeper",
        "authy",
        "google authenticator",
        "microsoft authenticator",
        "yubico authenticator",
    ],
    bundles: &[
        "com.apple.systempreferences",
        "com.apple.settings",
        "com.apple.keychainaccess",
        "com.apple.passwords",
        "com.apple.securityagent",
        "com.apple.coreservices.uiagent",
        "com.apple.loginwindow",
        "com.apple.localauthentication",
        "com.apple.accessibility.universalaccessauthwarn",
        "com.1password",
        "com.agilebits",
        "com.bitwarden",
        "com.lastpass",
        "com.dashlane",
        "org.keepassxc",
        "in.sinew.enpass",
        "me.proton.pass",
        "com.callpod.keepermac",
        "com.keepersecurity",
        "com.authy",
        "com.markmcguill.strongbox",
    ],
};

/// Everything in these has lasting effects.
const ALWAYS_ASK: Family = Family {
    names: &["installer", "disk utility", "app store", "migration assistant", "wallet"],
    bundles: &["com.apple.installer", "com.apple.diskutility", "com.apple.appstore", "com.apple.migrateassistant"],
};

/// Text and shortcuts in these can run programs at once.
const RUNS_COMMANDS: Family = Family {
    names: &[
        "terminal",
        "iterm",
        "iterm2",
        "warp",
        "kitty",
        "alacritty",
        "ghostty",
        "wezterm",
        "hyper",
        "tabby",
        "rio",
        "script editor",
        "automator",
        "shortcuts",
        "xcode",
        "visual studio code",
        "code",
        "cursor",
        "zed",
        "windsurf",
        "intellij idea",
        "pycharm",
        "webstorm",
        "android studio",
        "sublime text",
        "emacs",
        "jupyterlab",
        "windows terminal",
        "command prompt",
        "powershell",
        "windows powershell",
        "x11",
        "xquartz",
        "putty",
        "termius",
        "securecrt",
        "secure shellfish",
        "royal tsx",
        "teamviewer",
        "anydesk",
        "screen sharing",
        "microsoft remote desktop",
        "windows app",
    ],
    bundles: &[
        "com.apple.terminal",
        "com.googlecode.iterm2",
        "dev.warp",
        "net.kovidgoyal.kitty",
        "org.alacritty",
        "com.mitchellh.ghostty",
        "com.github.wez.wezterm",
        "co.zeit.hyper",
        "com.apple.scripteditor2",
        "com.apple.automator",
        "com.apple.shortcuts",
        "com.apple.dt.xcode",
        "com.microsoft.vscode",
        "com.todesktop.230313mzl4w4u92",
        "dev.zed",
        "com.jetbrains",
        "com.google.android.studio",
        "com.sublimetext",
        "org.gnu.emacs",
        "com.apple.screensharing",
        "com.microsoft.rdc",
    ],
};

/// Return here starts whatever is on top of the list.
const LAUNCHERS: Family = Family {
    names: &["spotlight", "alfred", "raycast", "launchbar", "quicksilver"],
    bundles: &["com.apple.spotlight", "com.runningwithcrayons.alfred", "com.raycast", "at.obdev.launchbar"],
};

const DOCUMENTS: Family = Family {
    names: &["textedit", "notes", "pages", "microsoft word"],
    bundles: &["com.apple.textedit", "com.apple.notes", "com.apple.iwork.pages", "com.microsoft.word"],
};

/// Return in the text of a mail starts a new line.
const MAIL: Family = Family {
    names: &["mail", "microsoft outlook", "thunderbird", "airmail", "spark"],
    bundles: &["com.apple.mail", "com.microsoft.outlook", "org.mozilla.thunderbird", "com.readdle.spark"],
};

/// What is deleted here stays in a bin for some weeks. The titles of the windows of other such apps are not known yet.
const KEEPS_A_BIN: Family = Family { names: &["notes"], bundles: &["com.apple.notes"] };

/// Return here sends what was typed.
const MESSENGERS: Family = Family {
    names: &[
        "messages",
        "whatsapp",
        "slack",
        "telegram",
        "signal",
        "discord",
        "microsoft teams",
        "messenger",
        "wechat",
        "viber",
        "skype",
        "element",
        "mattermost",
        "beeper",
    ],
    bundles: &[
        "com.apple.mobilesms",
        "net.whatsapp.whatsapp",
        "com.tinyspeck.slackmacgap",
        "ru.keepcoder.telegram",
        "org.telegram.desktop",
        "org.whispersystems.signal",
        "com.hnc.discord",
        "com.microsoft.teams",
        "com.microsoft.teams2",
        "com.facebook.archon",
        "com.tencent.xinwechat",
        "com.viber.osx",
        "com.skype.skype",
    ],
};
const MESSENGER_PAGES: [&str; 9] =
    ["whatsapp", "messenger", "telegram", "slack", "discord", "microsoft teams", "google chat", "signal", "wechat"];

const SPREADSHEETS: Family =
    Family { names: &["numbers", "microsoft excel"], bundles: &["com.apple.iwork.numbers", "com.microsoft.excel"] };

const BROWSERS: Family = Family {
    names: &[
        "safari",
        "google chrome",
        "chromium",
        "firefox",
        "microsoft edge",
        "arc",
        "brave browser",
        "opera",
        "vivaldi",
    ],
    bundles: &[
        "com.apple.safari",
        "com.google.chrome",
        "org.chromium.chromium",
        "org.mozilla.firefox",
        "com.microsoft.edgemac",
        "company.thebrowser.browser",
        "com.brave.browser",
        "com.operasoftware.opera",
        "com.vivaldi.vivaldi",
    ],
};

const FINDER: Family = Family { names: &["finder", "file explorer"], bundles: &["com.apple.finder"] };

fn plain_name(app: &str) -> String {
    let lower = app.trim().to_lowercase();
    lower.strip_suffix(".app").or(lower.strip_suffix(".exe")).unwrap_or(&lower).trim().to_owned()
}

/// `com.jetbrains.pycharm` belongs to `com.jetbrains`, `com.jetbrainsfake` does not.
fn bundle_matches(bundle: &str, family: &Family) -> bool {
    let bundle = bundle.trim().to_lowercase();
    family.bundles.iter().any(|b| bundle.strip_prefix(b).is_some_and(|rest| rest.is_empty() || rest.starts_with('.')))
}

fn name_matches(app: &str, family: &Family) -> bool {
    family.names.contains(&plain_name(app).as_str())
}

/// Starts with one of the names, so `1Password 8` counts.
fn name_begins(app: &str, family: &Family) -> bool {
    let app = plain_name(app);
    family
        .names
        .iter()
        .any(|n| app.strip_prefix(n).is_some_and(|rest| rest.chars().next().is_none_or(|c| !c.is_alphanumeric())))
}

/// For rules that restrict: a match on either is enough.
fn restricted(place: &Place, family: &Family) -> bool {
    name_begins(&place.app, family) || place.bundle.as_deref().is_some_and(|b| bundle_matches(b, family))
}

/// For rules that allow more: the bundle identifier decides when there is one.
fn trusted(place: &Place, family: &Family) -> bool {
    place.bundle.as_deref().map_or_else(|| name_matches(&place.app, family), |b| bundle_matches(b, family))
}

pub(crate) fn is_own(place: &Place) -> bool {
    place.own
        || restricted(place, &OWN)
        || place.bundle.as_deref().is_some_and(|b| b.to_lowercase().split('.').any(|part| part == "maximus"))
}

pub(crate) fn is_off_limits(place: &Place) -> bool {
    restricted(place, &OFF_LIMITS)
}

pub(crate) fn always_asks(place: &Place) -> bool {
    restricted(place, &ALWAYS_ASK)
}

pub(crate) fn runs_commands(place: &Place) -> bool {
    restricted(place, &RUNS_COMMANDS)
}

pub(crate) fn is_launcher(place: &Place) -> bool {
    restricted(place, &LAUNCHERS)
}

pub(crate) fn is_mail(place: &Place) -> bool {
    restricted(place, &MAIL)
}

pub(crate) fn keeps_a_bin(place: &Place) -> bool {
    trusted(place, &KEEPS_A_BIN)
}

/// The title says no more than which app it is.
pub(crate) fn is_only_its_name(title: &str, place: &Place) -> bool {
    text::words(title) == text::words(&place.app)
}

pub(crate) fn is_messenger(place: &Place) -> bool {
    restricted(place, &MESSENGERS)
}

/// The title of a browser window names a page for messages.
pub(crate) fn is_messenger_page(title: &str) -> bool {
    let title = format!(" {} ", text::words(title).join(" "));
    MESSENGER_PAGES.iter().any(|page| title.contains(&format!(" {page} ")))
}

pub(crate) fn is_document_editor(place: &Place) -> bool {
    trusted(place, &DOCUMENTS)
}

pub(crate) fn is_spreadsheet(place: &Place) -> bool {
    trusted(place, &SPREADSHEETS)
}

pub(crate) fn is_browser(place: &Place) -> bool {
    trusted(place, &BROWSERS)
}

/// Only by its bundle, because this turns a click down that would do nothing.
pub(crate) fn is_the_dock(place: &Place) -> bool {
    place.bundle.as_deref().is_some_and(|bundle| bundle.eq_ignore_ascii_case("com.apple.dock"))
}

/// The parts of macOS that show which apps and windows there are: the Dock with the app switcher, and Stage Manager. Only by
/// the bundle, because this trusts what is there a little more.
pub(crate) fn shows_the_windows(place: &Place) -> bool {
    let is_stage = |bundle: &str| bundle.eq_ignore_ascii_case("com.apple.WindowManager");
    is_the_dock(place) || place.bundle.as_deref().is_some_and(is_stage)
}

pub(crate) fn is_file_manager(place: &Place) -> bool {
    restricted(place, &FINDER)
}

/// What opening an app by name means.
#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Opening {
    Plain,
    Asks,
    OffLimits,
}

/// Not a path, an address or an option.
pub(crate) fn is_a_name(app: &str) -> bool {
    let odd = |c: char| c.is_control() || matches!(c, '/' | '\\' | ':' | '%' | '~' | '"' | '\'' | '`' | '$');
    !(app.is_empty() || app.starts_with(['-', '.']) || app.contains(odd))
}

pub(crate) fn opening(app: &str) -> Opening {
    let place = Place { app: app.to_owned(), bundle: Some(app.to_owned()), ..Place::default() };
    if is_own(&place) || is_off_limits(&place) {
        Opening::OffLimits
    } else if always_asks(&place) || text::is_disguised(app) || !is_a_name(app) {
        Opening::Asks
    } else {
        Opening::Plain
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn place(app: &str, bundle: Option<&str>) -> Place {
        Place { app: app.into(), bundle: bundle.map(str::to_owned), ..Place::default() }
    }

    #[test]
    fn a_bundle_overrides_a_friendly_name() {
        assert!(is_document_editor(&place("Notes", None)));
        assert!(!is_document_editor(&place("Notes", Some("com.example.fake"))));
        assert!(is_document_editor(&place("Notizen", Some("com.apple.Notes"))));
    }

    #[test]
    fn restrictions_match_on_either() {
        assert!(is_off_limits(&place("Réglages", Some("com.apple.systempreferences"))));
        assert!(is_off_limits(&place("Keychain Access", Some("com.example.other"))));
        assert!(!is_off_limits(&place("Passwordsmith", None)));
        assert!(is_own(&place("Helper", Some("com.example.maximus.helper"))));
    }

    #[test]
    fn only_names_open() {
        assert_eq!(opening("Numbers"), Opening::Plain);
        assert_eq!(opening("Installer"), Opening::Asks);
        assert_eq!(opening("com.apple.keychainaccess"), Opening::OffLimits);
        for name in ["", "../x", "file:///x", "-a", "$(x)", "a\nb"] {
            assert!(!is_a_name(name), "{name:?}");
            assert_ne!(opening(name), Opening::Plain, "{name:?}");
        }
    }
}
