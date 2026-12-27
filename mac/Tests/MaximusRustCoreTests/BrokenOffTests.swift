import MaximusKit
import MaximusRustCore
import Testing

/// The word that is missing at the end may have been "don't". So a message goes out without a question only if the server says that it
/// was asked for, and the app that the sentence was heard to its end.
struct BrokenOffTests {
    enum Way: CaseIterable { case pressReturn, typeWithReturn, clickSend }
    enum End: CaseIterable { case cut, foundOutLater, nobodySays, wholeAfterAll, whole }

    @Test(arguments: Way.allCases, End.allCases) func everyMessageAsksIfTheServerSaysNothing(_ way: Way, _ end: End) throws {
        #expect(try !goesOut(way, end, requested: nil))
    }

    @Test(arguments: Way.allCases, End.allCases) func aMessageThatWasAskedForGoesOutIfTheEndWasHeard(_ way: Way, _ end: End) throws {
        #expect(try goesOut(way, end, requested: ["to": "Mom", "text": "Hi"]) == (end == .whole || end == .wholeAfterAll))
    }

    @Test func anotherTextOrRecipientAsks() throws {
        #expect(try !goesOut(.pressReturn, .whole, requested: ["to": "Mom", "text": "Hi there"]))
        #expect(try !goesOut(.pressReturn, .whole, requested: ["to": "Dad", "text": "Hi"]))
    }

    /// Whether it does without a question, with the settings of the real app. If not, there has to be a question.
    private func goesOut(_ way: Way, _ end: End, requested: JSONValue?) throws -> Bool {
        let core = RustCore(settings: AppSettings().core)
        func tell(_ event: JSONValue, at time: UInt64) throws -> [JSONValue] {
            try #require(JSONValue(parsing: core.handle(event.text, nowMs: time)).array)
        }
        _ = try tell(CoreEvent.speech(.started).json, at: 0)
        _ = try tell(CoreEvent.speech(.partial).json, at: 100)
        switch end {
        case .whole: _ = try tell(CoreEvent.speech(.ended).json, at: 200)
        case .cut: _ = try tell(CoreEvent.speech(.ended, isCut: true).json, at: 200)
        case .foundOutLater:
            _ = try tell(CoreEvent.speech(.ended, isUnsure: true).json, at: 200)
            _ = try tell(CoreEvent.speechComplete(isCut: true).json, at: 300)
        case .nobodySays: _ = try tell(CoreEvent.speech(.ended, isUnsure: true).json, at: 200)
        case .wholeAfterAll:
            _ = try tell(CoreEvent.speech(.ended, isUnsure: true).json, at: 200)
            _ = try tell(CoreEvent.speechComplete(isCut: false).json, at: 300)
        }
        let step: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1]
        _ = try tell(["event": "task", "message": .object(step.merging(["state": "working", "title": "Message"]) { $1 })], at: 400)
        let action = step.merging(["id": "a", "frame": 1, "display": 1]) { $1 }.merging(Self.action(way)) { $1 }
            .merging(requested.map { ["requested": $0] } ?? [:]) { $1 }
        // Nobody waits longer than this for the app to find out how the sentence ended.
        let first = try tell(["event": "action", "message": .object(action)], at: 2_000)
        let check = try #require(first.first { $0["effect"] == "check_target" })
        let seen: [String: JSONValue] = [
            "event": "target_checked", "id": "a", "check": check["check"] ?? 0, "found": true, "secure": false, "app": "Safari",
            "window": "WhatsApp", "element": "e",
        ]
        let effects = try tell(.object(seen.merging(Self.control(way)) { $1 }), at: 2_100)
        let runs = effects.contains { $0["effect"] == "perform" }
        #expect(runs != effects.contains { $0["effect"] == "approval_show" })
        guard !runs else { return true }
        // Waiting is no yes.
        let later = try tell(["event": "tick"], at: 60_000)
        #expect(!later.contains { $0["effect"] == "perform" })
        return false
    }

    private static func action(_ way: Way) -> [String: JSONValue] {
        switch way {
        case .pressReturn: ["kind": "key", "keys": ["return"]]
        case .typeWithReturn: ["kind": "type", "text": "Hi\n", "target": ["label": "Type a message to Mom", "role": "text area"]]
        case .clickSend: ["kind": "click", "x": 900, "y": 80, "target": ["label": "Send", "role": "button"]]
        }
    }

    /// Just what would go out without a question if the server could say that it was asked for.
    private static func control(_ way: Way) -> [String: JSONValue] {
        let field: [String: JSONValue] = [
            "label": "Type a message to Mom", "role": "text area", "context": [["name": "Text", "value": "Mom"]],
        ]
        return switch way {
        case .pressReturn: field.merging(["value": "Hi"]) { $1 }
        case .typeWithReturn: field.merging(["value": ""]) { $1 }
        case .clickSend:
            ["label": "Send", "role": "button", "context": [["name": "Text", "value": "Mom"], ["name": "Type a message to Mom", "value": "Hi"]]]
        }
    }
}
