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

    @Test func fixturesAreFound() { #expect(Self.fixtures.count >= 5) }

    @Test(arguments: fixtures) func standInPasses(_ file: URL) throws {
        try replay(file, with: StandInCore())
    }

    @Test(.enabled(if: RustCore.isLinked), arguments: fixtures) func rustCorePasses(_ file: URL) throws {
        try replay(file, with: RustCore(settings: [:]))
    }

    private func replay(_ file: URL, with core: any Core) throws {
        let fixture = try JSONValue(parsing: String(contentsOf: file, encoding: .utf8))
        for (index, step) in (fixture["steps"]?.array ?? []).enumerated() {
            let event = try #require(step["in"])
            let at = UInt64(try #require(step["at"]?.number))
            let effects = try #require(JSONValue(parsing: core.handle(event.text, nowMs: at)).array)
            let names = effects.compactMap { $0["effect"]?.string }
            #expect(names.count == effects.count, "every effect has a name")
            _ = try effects.map(CoreEffect.init)
            for name in step["expect"]?.array?.compactMap(\.string) ?? [] {
                #expect(names.contains(name), "\(file.lastPathComponent) step \(index) should give \(name), gave \(names)")
            }
            for name in step["never"]?.array?.compactMap(\.string) ?? [] {
                #expect(!names.contains(name), "\(file.lastPathComponent) step \(index) must not give \(name)")
            }
        }
    }
}
