import Foundation

/// A request that needs no model: its words say all of it, and what it does can be undone at once.
///
/// Only whole sentences from the table below count, so that no meaning is guessed from loose words. Whatever is not in it
/// goes to the server as it is. For a step on the computer, the core still decides whether it runs here: see `simple` in
/// contract/README.md. To add a phrase, add a line to `phrases`, and a line to the tests.
public struct SimpleRequest: Sendable, Equatable {
    public enum Step: Sendable, Equatable {
        /// Done by the app at once, also without a server.
        case stop
        case clearDrawings
        /// Thousandths of the display's height, down the page. In the window under the person's pointer.
        case scroll(dy: Double)
        /// Goes to the app in front. With `apps`, only if that is one of them, because elsewhere the key means something else.
        case key([String], apps: Set<String>?)
    }

    public let step: Step

    /// Nothing unless the whole text is one of the phrases.
    public init?(_ text: String) {
        guard let step = Self.phrases[Self.plain(text)] else { return nil }
        self.step = step
    }

    /// The step for the core. Nothing for what the app does itself, and for a key whose meaning in the app in front is not known.
    /// - Parameter front: the bundle of the app in front, if that is certain.
    public func action(front: String?) -> JSONValue? {
        switch step {
        case .stop, .clearDrawings: nil
        case .scroll(let dy): ["kind": "scroll", "dy": .number(dy)]
        case .key(let keys, let apps):
            if let apps, !(front.map(apps.contains) ?? false) { nil } else { ["kind": "key", "keys": .array(keys.map(JSONValue.string))] }
        }
    }

    /// The app does it without the core, as it always did.
    var isDoneByTheApp: Bool { step == .stop || step == .clearDrawings }

    /// These words can still grow into a step for the core, so a sentence that is being said is not sent on yet.
    public static func mayBecome(_ text: String) -> Bool {
        let said = plain(text)
        guard let first = said.split(separator: " ").first, !takesBack.contains(String(first)) else { return false }
        return forTheCore.contains { $0.hasPrefix(said) || "please \($0)".hasPrefix(said) }
    }

    /// The first words of what takes something back or ends it: `_CUES` and `_GIVE_UP` in the server's `hearing.py`. What begins
    /// so is never held back, whatever the table says, because the server stops old work on the unfinished word.
    static let takesBack: Set<String> = [
        "no", "nope", "wait", "actually", "sorry", "oops", "scratch", "i", "not", "stop", "cancel", "never", "nevermind", "forget", "hold",
    ]

    // MARK: The table

    private static let little = 200.0, some = 500.0, page = 850.0
    /// Where Command with a bracket goes back and forward, and does nothing else.
    private static let browsing: Set<String> = [
        "com.apple.Safari", "com.apple.SafariTechnologyPreview", "com.google.Chrome", "org.mozilla.firefox", "com.microsoft.edgemac",
        "com.brave.Browser", "company.thebrowser.Browser", "com.vivaldi.Vivaldi", "com.operasoftware.Opera", "com.apple.finder",
        "com.apple.systempreferences",
    ]

    /// In lower case, with single spaces and without punctuation or "please".
    static let phrases: [String: Step] = [
        "stop": .stop,
        "cancel": .stop,
        "clear": .clearDrawings,
        "clear that": .clearDrawings,
        "clear the drawings": .clearDrawings,
        "scroll down": .scroll(dy: some),
        "scroll down a little": .scroll(dy: little),
        "scroll down a bit": .scroll(dy: little),
        "scroll down a page": .scroll(dy: page),
        "scroll down one page": .scroll(dy: page),
        "page down": .scroll(dy: page),
        "scroll up": .scroll(dy: -some),
        "scroll up a little": .scroll(dy: -little),
        "scroll up a bit": .scroll(dy: -little),
        "scroll up a page": .scroll(dy: -page),
        "scroll up one page": .scroll(dy: -page),
        "page up": .scroll(dy: -page),
        "scroll to the top": .key(["home"], apps: nil),
        "scroll to the bottom": .key(["end"], apps: nil),
        "go back": .key(["cmd", "["], apps: browsing),
        "go forward": .key(["cmd", "]"], apps: browsing),
    ]

    private static let forTheCore = phrases.filter { $0.value != .stop && $0.value != .clearDrawings }.keys.sorted()

    /// The same words however they are written: "Scroll down, please." is "scroll down".
    static func plain(_ text: String) -> String {
        let words = text.lowercased().replacingOccurrences(of: ",", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
            .split(whereSeparator: \.isWhitespace).map(String.init)
        // Once, at one end. More than that is another sentence.
        let polite = words.count > 1 && words.first == "please" ? Array(words.dropFirst()) : words.count > 1 && words.last == "please" ? Array(words.dropLast()) : words
        return polite.joined(separator: " ")
    }
}
