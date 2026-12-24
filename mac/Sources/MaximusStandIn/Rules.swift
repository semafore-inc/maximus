import Foundation
import MaximusKit

/// The stand-in's short version of the levels in docs/safety.md.
enum Rules {
    enum Verdict: Equatable {
        case allow
        case ask(Approval)
        case refuse
        case missing
    }

    private static let consequential: Set<String> = [
        "send", "submit", "buy", "pay", "purchase", "order", "share", "post", "publish", "install", "delete",
        "remove", "erase", "empty", "confirm", "transfer", "book",
    ]
    private static let known: Set<String> = [
        "button", "tab", "radio", "checkbox", "cell", "menu item", "text field", "text area", "link", "image", "row",
        "pop up button", "slider",
    ]

    /// An edit that came from unfinished speech waits a moment for a correction.
    static func needsSettling(_ action: Action) -> Bool {
        action.fromPartial && [.type, .drag, .key].contains(action.kind)
    }

    static func judge(_ action: Action, _ reading: JSONValue) -> Verdict {
        guard reading["found"]?.bool == true else { return .missing }
        guard reading["secure"]?.bool != true, reading["app"]?.string != "Maximus" else { return .refuse }
        // The core judges the app that would really open, so it has to be known.
        if action.kind == .openApp { return reading["bundle"]?.string == nil ? .refuse : .allow }
        let label = reading["label"]?.string ?? ""
        let role = reading["role"]?.string ?? ""
        if let target = action.target, !matches(target.label, label) { return .missing }
        if action.kind == .scroll { return .allow }
        let words = Set(label.lowercased().split { !$0.isLetter }.map(String.init))
        let clear = known.contains(role.lowercased()) && !label.isEmpty && words.isDisjoint(with: consequential)
        guard !clear || presses(action.keys) else { return .allow }
        return .ask(approval(action, reading, label: label))
    }

    /// For an app, the action also names the bundle that was judged.
    static func judged(_ action: Action, _ reading: JSONValue) -> Action {
        guard action.kind == .openApp, let bundle = reading["bundle"], var fields = action.json.object else { return action }
        fields["bundle"] = bundle
        return (try? Action(.object(fields))) ?? action
    }

    private static func matches(_ expected: String, _ real: String) -> Bool {
        expected.isEmpty || expected.caseInsensitiveCompare(real) == .orderedSame
    }

    /// Return can press whatever button is the default, so it is never harmless.
    private static func presses(_ keys: [String]) -> Bool {
        !Set(keys.map { $0.lowercased() }).isDisjoint(with: ["return", "enter"])
    }

    private static func approval(_ action: Action, _ reading: JSONValue, label: String) -> Approval {
        let app = reading["app"]?.string ?? ""
        let context = reading["context"]?.array ?? []
        let details = context.compactMap { item -> Detail? in
            guard let name = item["name"]?.string, let value = item["value"]?.string else { return nil }
            return Detail(name, value)
        }
        let covered: JSONValue = ["action": action.json, "label": .string(label), "app": .string(app), "context": .array(context)]
        let summary = label.isEmpty ? "Press an unnamed control in \(app)?" : "\(label) in \(app)?"
        return Approval(id: action.id, digest: covered.text, summary: summary, details: details)
    }
}
