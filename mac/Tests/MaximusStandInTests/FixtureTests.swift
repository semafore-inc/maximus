import Foundation
import MaximusKit
import MaximusRustCore
import MaximusStandIn
import Testing

/// Replays `contract/fixtures/`, which every core must pass.
struct FixtureTests {
    static let fixtures: [URL] = {
        let folder = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("contract/fixtures")
        let files = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        return files.filter { $0.pathExtension == "json" }.sorted { $0.path < $1.path }
    }()

    /// Stricter rules that only the Rust core has. The stand-in never drives anything but the practice window.
    static let onlyForTheRealCore: Set<String> = [
        "clear_clause_navigates_at_once", "drag_is_checked_at_both_ends", "edit_from_partial_waits", "reconnect_looks_again",
        "send_never_starts_from_partial", "typed_line_break_asks",
    ]
    static let forTheStandIn = fixtures.filter { !onlyForTheRealCore.contains($0.deletingPathExtension().lastPathComponent) }

    @Test func fixturesAreFound() { #expect(Self.fixtures.count >= 5) }

    @Test(arguments: forTheStandIn) func standInPasses(_ file: URL) throws {
        try replay(file, with: StandInCore())
    }

    @Test(.enabled(if: RustCore.isLinked), arguments: fixtures) func rustCorePasses(_ file: URL) throws {
        try replay(file, with: RustCore(settings: [:]))
    }

    /// A name matches the effect of that name. An object matches when every field it gives is equal, at any depth.
    static func matches(_ wanted: JSONValue, _ effect: JSONValue) -> Bool {
        wanted.string.map { effect["effect"]?.string == $0 } ?? holds(wanted, effect)
    }

    private static func holds(_ wanted: JSONValue, _ real: JSONValue?) -> Bool {
        guard let fields = wanted.object else { return wanted == real }
        return real?.object != nil && fields.allSatisfy { holds($0.value, real?[$0.key]) }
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
        let numbersLooks = text.contains("$check")
        let fixture = try JSONValue(parsing: text)
        var shown: (approval: JSONValue, digest: JSONValue)?
        var check: JSONValue?
        for (index, step) in (fixture["steps"]?.array ?? []).enumerated() {
            var fields = try #require(step["in"]?.object)
            if fields["approval"] == "$approval" { fields["approval"] = shown?.approval }
            if fields["digest"] == "$digest" { fields["digest"] = shown?.digest }
            if fields["check"] == "$check" { fields["check"] = check }
            // Older files leave the number out. Files that use it anywhere mean what they leave out.
            if !numbersLooks, fields["event"] == "target_checked", fields["check"] == nil { fields["check"] = check }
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
