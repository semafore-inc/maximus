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

    private func replay(_ file: URL, with core: any Core) throws {
        let fixture = try JSONValue(parsing: String(contentsOf: file, encoding: .utf8))
        var shown: (approval: JSONValue, digest: JSONValue)?
        for (index, step) in (fixture["steps"]?.array ?? []).enumerated() {
            var fields = try #require(step["in"]?.object)
            if fields["approval"] == "$approval" { fields["approval"] = shown?.approval }
            if fields["digest"] == "$digest" { fields["digest"] = shown?.digest }
            let event = JSONValue.object(fields)
            let at = UInt64(try #require(step["at"]?.number))
            let effects = try #require(JSONValue(parsing: core.handle(event.text, nowMs: at)).array)
            let names = effects.compactMap { $0["effect"]?.string }
            #expect(names.count == effects.count, "every effect has a name")
            _ = try effects.map(CoreEffect.init)
            if let card = effects.last(where: { $0["effect"] == "approval_show" }) {
                shown = (try #require(card["approval"]), try #require(card["digest"]))
            }
            var rest = names[...]
            for name in step["expect"]?.array?.compactMap(\.string) ?? [] {
                let place = rest.firstIndex(of: name)
                #expect(place != nil, "\(file.lastPathComponent) step \(index) should give \(name) in order, gave \(names)")
                if let place { rest = rest[(place + 1)...] }
            }
            let sent = effects.filter { $0["effect"] == "send" && $0["track"] == "maximus.result" }.compactMap { $0["payload"] }
            for (id, status) in step["results"]?.object ?? [:] {
                #expect(
                    sent.contains { $0["id"]?.string == id && $0["status"] == status },
                    "\(file.lastPathComponent) step \(index) should report \(id) as \(status.text)")
            }
            for name in step["never"]?.array?.compactMap(\.string) ?? [] {
                #expect(!names.contains(name), "\(file.lastPathComponent) step \(index) must not give \(name)")
            }
        }
    }
}
