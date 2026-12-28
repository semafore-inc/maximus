import Foundation

/// The steps of the request that is open, as the server proposed them and as the core says they ended. If the request does
/// not finish, the bar says from this what was done and what was not. Only in memory, and never in the log.
public struct Trail: Sendable, Equatable {
    /// One step, by what it does and the name of its control. What a step typed is not kept.
    public struct Step: Sendable, Equatable {
        let kind: String
        /// The control, or the app that was opened. Empty if it has no name.
        let name: String

        static let longestName = 40

        /// "clicked “Save”".
        var did: String { words(Self.done[kind] ?? "did a step") }
        /// "click “Save”".
        var toDo: String { words(Self.plan[kind] ?? "do a step") }

        /// For the server, which reads the name as if the person had typed it: "Send again" becomes "Send …".
        var forTheServer: Step { Step(kind: kind, name: name.replacingOccurrences(of: Self.twice, with: "…", options: [.regularExpression, .caseInsensitive])) }

        /// The words with which people ask for a step a second time, as `_AGAIN` in the server's `refusals.py` has them.
        private static let twice = #"\b(again|anyway|once\W+more|repeat|retry)\b"#

        private func words(_ verb: String) -> String {
            guard !name.isEmpty, Self.done[kind] != nil, !Self.unnamed.contains(kind) else { return verb }
            return kind == "open_app" ? "\(verb) \(name)" : "\(verb) “\(name)”"
        }

        private static let unnamed: Set<String> = ["scroll", "key", "note", "clear"]
        private static let done = [
            "click": "clicked", "double_click": "double-clicked", "right_click": "right-clicked", "drag": "dragged", "scroll": "scrolled",
            "type": "typed into", "key": "pressed keys", "open_app": "opened", "point": "pointed at", "highlight": "marked", "circle": "marked",
            "arrow": "pointed at", "note": "left a note", "clear": "removed the drawings",
        ]
        private static let plan = [
            "click": "click", "double_click": "double-click", "right_click": "right-click", "drag": "drag", "scroll": "scroll", "type": "type into",
            "key": "press keys", "open_app": "open", "point": "point at", "highlight": "mark", "circle": "mark", "arrow": "point at",
            "note": "leave a note", "clear": "remove the drawings",
        ]
    }

    /// The step that did not end well, and why, in plain words.
    public struct Stuck: Sendable, Equatable {
        public let step: Step
        /// The core cannot tell whether it ran.
        public let mayHaveRun: Bool
        let why: String
    }

    public enum Ending: Sendable, Equatable {
        /// The server ended the request.
        case gaveUp
        /// The connection came too late, and the words were never sent.
        case notSent
    }

    public private(set) var done: [Step] = []
    public private(set) var stuck: Stuck?
    public var ending = Ending.gaveUp
    /// Steps of earlier tries that may have run.
    private var unsure: [Step] = []
    /// The person said no to a step, in this try or an earlier one.
    private var hasNo = false
    private var proposed: [String: Step] = [:]

    public init() {}

    /// The server proposed a step.
    public mutating func proposed(_ action: JSONValue) {
        guard let id = action["id"]?.string, let kind = action["kind"]?.string else { return }
        proposed[id] = Step(kind: kind, name: Self.clean(action["target"]?["label"]?.string ?? action["app"]?.string ?? ""))
    }

    /// The core says how a step ended.
    public mutating func ended(_ result: JSONValue) {
        guard let id = result["id"]?.string, let asked = proposed.removeValue(forKey: id), let status = result["status"]?.string else { return }
        // The control that was really there.
        let real = result["target"]?["label"]?.string.map(Self.clean) ?? ""
        let step = real.isEmpty ? asked : Step(kind: asked.kind, name: real)
        switch status {
        case "done": (done, stuck) = (done + [step], nil)
        // It only waited behind the one that did not work.
        case "cancelled": break
        default:
            stuck = Stuck(step: step, mayHaveRun: status == "unknown", why: Self.why(status, result["reason"]?.string))
            hasNo = hasNo || status == "denied"
        }
    }

    /// What was done and what was not, as one plain sentence.
    public var sentence: String {
        if ending == .notSent { return "Maximus was not connected in time, so this was not sent. Nothing was done" }
        guard let stuck else {
            return done.isEmpty ? "Maximus gave up before it did anything, and did not say why" : "I \(didWords), but could not finish the rest"
        }
        if stuck.mayHaveRun {
            let start = done.isEmpty ? "I" : "I \(didWords), and"
            return "\(start) may have \(stuck.step.did), and cannot tell. Check your screen before you try again"
        }
        let failed = "could not \(stuck.step.toDo), because \(stuck.why)"
        return done.isEmpty ? "Nothing was done. I \(failed)" : "I \(didWords), but \(failed)"
    }

    /// For the server, so that it does not do them again. Of many, it hears at least that there were more.
    var doneWords: String {
        guard !hasNo else { return done.isEmpty ? "" : "\(done.count) step\(done.count == 1 ? "" : "s")" }
        let more = done.count - Self.mostNamed
        return ((more > 0 ? ["\(more) earlier step\(more == 1 ? "" : "s")"] : []) + done.suffix(Self.mostNamed).map(\.forTheServer.did)).joined(separator: ", ")
    }

    /// For the server, instead of the whole request: what is done, what is still to do, and what may be done. Nothing if no
    /// step ran, so that the request can simply be asked again.
    var restWords: String? {
        let unsure = mayBeDone
        guard !done.isEmpty || !unsure.isEmpty else { return nil }
        let known = done.isEmpty ? nil : "Done already: \(doneWords)."
        let next = stuck?.mayHaveRun == true ? nil : stuckWords.map { "\($0), and what comes after it" }
        let toDo = next ?? (unsure.isEmpty ? "the rest" : nil)
        return [known, toDo.map { "Still to do: \($0)." }, lookWords].compactMap(\.self).joined(separator: " ")
    }

    /// For the server: what may be done, so that it looks before it does that.
    var lookWords: String? {
        let unsure = mayBeDone
        guard !unsure.isEmpty else { return nil }
        guard !hasNo else { return "\(unsure.count == 1 ? "One step" : "\(unsure.count) steps") may be done already, so look at the screen first." }
        return "This may be done already, so look at the screen first: \(unsure.map(\.forTheServer.did).joined(separator: ", "))."
    }

    /// For the server: the step that did not end well. After a no of the person, nothing here names a control, because the
    /// server takes the name of a step, or one like it, for the person asking for it after all.
    var stuckWords: String? { hasNo ? nil : stuck?.step.forTheServer.toDo }

    /// Together with what an earlier try of the same request came to.
    public func following(_ earlier: Trail) -> Trail {
        var both = self
        both.done = earlier.done + done
        both.hasNo = earlier.hasNo || hasNo
        if stuck == nil, done.isEmpty { both.stuck = earlier.stuck }
        both.unsure = (both.stuck == earlier.stuck ? earlier.unsure : earlier.mayBeDone) + unsure
        return both
    }

    private var mayBeDone: [Step] { unsure + (stuck.map { $0.mayHaveRun ? [$0.step] : [] } ?? []) }

    static let mostNamed = 6

    private var didWords: String {
        switch done.count {
        case 1: done[0].did
        case 2: "\(done[0].did) and \(done[1].did)"
        default: "did \(done.count) steps, the last: \(done[done.count - 1].did)"
        }
    }

    private static func why(_ status: String, _ reason: String?) -> String {
        switch reason {
        case "screen_moved": return "the screen changed just before"
        case "target_changed": return "something else was at that place"
        case "target_not_read": return "that control could not be read"
        case "takes_no_text": return "no text field had the keyboard"
        case "already_denied": return "you had said no to it"
        case "bad_element", "element_unknown": return "nobody could tell which control it was"
        case "old_rev", "no_request", "unfinished_speech": return "the request had changed meanwhile"
        case "too_many_actions": return "too many steps came at once"
        default: break
        }
        switch status {
        case "denied": return "you said no"
        case "refused": return "Maximus does not do that by itself"
        case "stale": return "the screen had changed"
        default: return "it did not work"
        }
    }

    /// A name comes from a page and stands in a sentence of Maximus, so it may not break the line or turn the writing round.
    private static func clean(_ name: String) -> String {
        let usable = name.unicodeScalars.filter {
            switch $0.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator, .privateUse, .surrogate, .unassigned: false
            default: true
            }
        }
        let short = String(String.UnicodeScalarView(usable.prefix(Step.longestName))).trimmingCharacters(in: .whitespaces)
        return usable.count > Step.longestName ? short + "…" : short
    }
}
