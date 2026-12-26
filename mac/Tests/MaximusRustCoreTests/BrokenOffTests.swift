import MaximusKit
import MaximusRustCore
import Testing

/// The word that is missing at the end may have been "don't". The server says nothing about what was asked for, so every way to
/// send a message asks, whether or not the core knows that the sentence broke off.
struct BrokenOffTests {
    enum Way: CaseIterable { case pressReturn, typeWithReturn, clickSend }
    enum End: CaseIterable { case cut, foundOutLater, whole }

    @Test(arguments: Way.allCases, End.allCases) func noMessageGoesOutWithoutAQuestion(_ way: Way, _ end: End) throws {
        let core = RustCore()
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
        }
        let step: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1]
        _ = try tell(["event": "task", "message": .object(step.merging(["state": "working", "title": "Message"]) { $1 })], at: 400)
        let action = step.merging(["id": "a", "frame": 1, "display": 1]) { $1 }.merging(Self.action(way)) { $1 }
        let first = try tell(["event": "action", "message": .object(action)], at: 500)
        let check = try #require(first.first { $0["effect"] == "check_target" })
        let seen: [String: JSONValue] = [
            "event": "target_checked", "id": "a", "check": check["check"] ?? 0, "found": true, "secure": false, "app": "Safari",
            "window": "WhatsApp", "element": "e",
        ]
        let effects = try tell(.object(seen.merging(Self.control(way)) { $1 }), at: 600)
        #expect(effects.contains { $0["effect"] == "approval_show" })
        #expect(!effects.contains { $0["effect"] == "perform" })
        // Waiting is no yes.
        let later = try tell(["event": "tick"], at: 60_000)
        #expect(!later.contains { $0["effect"] == "perform" })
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
