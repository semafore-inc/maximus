import Foundation
import MaximusKit
import MaximusRustCore
import Testing

/// Replays the contract's examples through the C interface.
struct FixtureTests {
    /// `scripts/build-core.sh` writes down where the examples of the core that it built are.
    static let fixtures: [URL] = {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let noted = try? String(contentsOf: root.appendingPathComponent(".core/fixtures-folder"), encoding: .utf8)
        let folder = noted.map { URL(fileURLWithPath: $0.trimmingCharacters(in: .whitespacesAndNewlines)) }
        let files = folder.flatMap { try? FileManager.default.contentsOfDirectory(at: $0, includingPropertiesForKeys: nil) }
        return (files ?? []).filter { $0.pathExtension == "json" }.sorted { $0.path < $1.path }
    }()

    @Test func fixturesAreFound() { #expect(Self.fixtures.count >= 43, "Run scripts/build-core.sh again") }

    @Test(arguments: fixtures) func theCorePasses(_ file: URL) throws {
        try replay(file, with: RustCore(settings: JSONValue(parsing: String(contentsOf: file, encoding: .utf8))["settings"] ?? [:]))
    }

    /// Without all of them, every message asks.
    @Test func theAppTellsTheCoreWhatItDoesForMessages() throws {
        let file = try #require(Self.fixtures.first { $0.lastPathComponent == "requested_message_goes_out_without_a_question.json" })
        let wanted = try JSONValue(parsing: String(contentsOf: file, encoding: .utf8))["settings"]?["tells"]
        #expect(wanted != nil && AppSettings().core["tells"] == wanted)
    }

    /// A name matches the effect of that name. An object matches when every field it gives is equal, at any depth.
    static func matches(_ wanted: JSONValue, _ effect: JSONValue) -> Bool {
        wanted.string.map { effect["effect"]?.string == $0 } ?? holds(wanted, effect)
    }

    private static func holds(_ wanted: JSONValue, _ real: JSONValue?) -> Bool {
        guard let fields = wanted.object else { return wanted == real }
        return real?.object != nil && fields.allSatisfy { holds($0.value, real?[$0.key]) }
    }

    @Test func theInstructionsFromTheSettingsAreSentAfterTheHello() throws {
        var settings = AppSettings()
        settings.instructions = "Use British spelling."
        let answer = RustCore(settings: settings.core).handle(CoreEvent.connection(up: true).json.text, nowMs: 0)
        let sent = try #require(JSONValue(parsing: answer).array).filter { $0["effect"] == "send" }
        #expect(sent.map { $0["track"]?.string } == ["maximus.hello", "maximus.instructions"])
        #expect(sent.last?["payload"]?["text"] == "Use British spelling.")
    }

    @Test func entriesMatchOnTheFieldsTheyGive() {
        let effect: JSONValue = ["effect": "send", "payload": ["event": "asked", "ask": 2, "list": [1, 2]]]
        #expect(Self.matches("send", effect) && !Self.matches("capture", effect))
        #expect(Self.matches(["effect": "send", "payload": ["ask": 2.0]], effect))
        #expect(!Self.matches(["effect": "send", "payload": ["ask": 3]], effect))
        #expect(!Self.matches(["effect": "send", "payload": ["list": [1]]], effect), "a list has to be equal")
        #expect(!Self.matches(["effect": "send", "payload": ["missing": [:]]], effect))
    }

    private func replay(_ file: URL, with core: any Core) throws {
        let text = try String(contentsOf: file, encoding: .utf8)
        let fixture = try JSONValue(parsing: text)
        var shown: (approval: JSONValue, digest: JSONValue)?
        var check: JSONValue?
        for (index, step) in (fixture["steps"]?.array ?? []).enumerated() {
            var fields = try #require(step["in"]?.object)
            if fields["approval"] == "$approval" { fields["approval"] = shown?.approval }
            if fields["digest"] == "$digest" { fields["digest"] = shown?.digest }
            if fields["check"] == "$check" { fields["check"] = check }
            let event = JSONValue.object(fields)
            let at = UInt64(try #require(step["at"]?.number))
            let effects = try #require(JSONValue(parsing: core.handle(event.text, nowMs: at)).array)
            let names = effects.compactMap { $0["effect"]?.string }
            #expect(names.count == effects.count, "every effect has a name")
            _ = try effects.map(CoreEffect.init)
            if let card = effects.last(where: { $0["effect"] == "approval_show" }) {
                shown = (try #require(card["approval"]), try #require(card["digest"]))
            }
            if let look = effects.last(where: { $0["effect"] == "check_target" }) { check = look["check"] }
            var rest = effects[...]
            for wanted in step["expect"]?.array ?? [] {
                let place = rest.firstIndex { Self.matches(wanted, $0) }
                #expect(place != nil, "\(file.lastPathComponent) step \(index) should give \(wanted.text) in order, gave \(effects.map(\.text))")
                if let place { rest = rest[(place + 1)...] }
            }
            let sent = effects.filter { $0["effect"] == "send" && $0["track"] == "maximus.result" }.compactMap { $0["payload"] }
            for (id, status) in step["results"]?.object ?? [:] {
                #expect(
                    sent.contains { $0["id"]?.string == id && $0["status"] == status },
                    "\(file.lastPathComponent) step \(index) should report \(id) as \(status.text)")
            }
            for unwanted in step["never"]?.array ?? [] {
                #expect(!effects.contains { Self.matches(unwanted, $0) }, "\(file.lastPathComponent) step \(index) must not give \(unwanted.text)")
            }
        }
    }
}
