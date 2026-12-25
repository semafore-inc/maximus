import Foundation
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusSemafore

/// Stop must work within 50 ms, whatever a server sends and however much of it. The connection, the core and the session are
/// the real ones. Only the messages are added by a relay, and the computer that is worked on is made up.
@MainActor @Suite(.serialized, .enabled(if: RealServer.python != nil, RealServer.missing), .timeLimit(.minutes(4)))
struct FloodTests {
    enum Kind: String, CaseIterable, Sendable { case pieces, longText, tasks, drawings, transcripts, unknown }

    static let limitMs = 50.0

    /// Written once for each round, since only what fits the present request makes the app work.
    private final class Source: @unchecked Sendable {
        private let kind: Kind
        private let lock = NSLock()
        private var round = 1, number = 0
        private let junk = "[" + Array(repeating: "{}", count: 80_000).joined(separator: ",") + "]"
        private let long = String(repeating: "\\ud83d\\ude00", count: 20_000)
        init(_ kind: Kind) { self.kind = kind }

        func next(round new: Int) { lock.withLock { round = new } }

        func message() -> String {
            let (round, number) = lock.withLock {
                self.number += 1
                return (self.round, self.number)
            }
            let common = "\"v\":1,\"epoch\":\(round),\"task\":\"t\(round)\",\"ask\":\(round)"
            func event(_ topic: String, _ data: String) -> String {
                "{\"type\":\"app.event\",\"payload\":{\"topic\":\"\(topic)\",\"data\":{\(data)},\"context_version\":0}}"
            }
            func action(_ data: String) -> String {
                event("maximus.action", "\(common),\"rev\":1,\"id\":\"f\(number)\",\"frame\":1,\"display\":1,\(data)")
            }
            // The core takes steps only for a task that it knows.
            if number % 40 == 1, kind != .tasks { return event("maximus.task", "\(common),\"rev\":1,\"state\":\"working\",\"title\":\"Flood\"") }
            switch kind {
            case .pieces: return action("\"kind\":\"note\",\"text\":\"a\",\"x\":1,\"y\":1,\"junk\":\(junk)")
            case .longText:
                return action("\"kind\":\"type\",\"text\":\"\(long)\",\"target\":{\"label\":\"Notes\",\"role\":\"text area\"}")
            case .tasks: return event("maximus.task", "\(common),\"rev\":\(number),\"state\":\"working\",\"title\":\"Flood \(number)\"")
            case .drawings: return action("\"kind\":\"circle\",\"x\":\(number % 1000),\"y\":500,\"w\":40,\"h\":40,\"text\":\"\(number)\"")
            case .transcripts:
                return "{\"type\":\"input.transcript\",\"payload\":{\"track_id\":\"mic\",\"utterance\":\(number),\"revision\":1,"
                    + "\"state\":\"live\",\"settled\":\"\(long)\",\"pending\":\"\",\"words\":[],\"start_us\":0}}"
            case .unknown: return event("maximus.later", common)
            }
        }
    }

    /// How long after the press the last thing happened. The press comes from another thread, as from the keyboard.
    private func press(_ app: WholeApp) async -> Double {
        await withCheckedContinuation { done in
            DispatchQueue.global(qos: .userInteractive).async {
                let pressed = ContinuousClock.now
                DispatchQueue.main.async {
                    MainActor.assumeIsolated { app.session.stop() }
                    done.resume(returning: (ContinuousClock.now - pressed) / .milliseconds(1))
                }
            }
        }
    }

    @Test(arguments: Kind.allCases, [true, false]) func stopIsQuickInAFlood(_ kind: Kind, paced: Bool) async throws {
        // Without anything that hears, the server says so, and the microphone stays off.
        let server = try await RealServer(kind == .transcripts ? ["speech": [[["at_ms": 600_000, "settled": "never"]]]] : [:])
        if kind == .transcripts, !server.hearsLiveWords { return print("A FLOOD OF WORDS IS NOT TESTED: it needs a newer semafore than 0.1.1") }
        let relay = try await Relay(to: server.port)
        let app = WholeApp(try ServerPlace("127.0.0.1:\(relay.port)"))
        try await app.connected()
        let source = Source(kind)
        relay.flood(paced: paced) { source.message() }
        var slowest = 0.0, slow = 0, rounds = 0, connected = 0
        while rounds < 12 {
            rounds += 1
            source.next(round: rounds)
            app.session.submit("Go on")
            if kind == .transcripts {
                // The bar shows words only while somebody speaks.
                app.session.setMicrophone(on: false)
                app.session.setMicrophone(on: true)
                app.link.onEvent?(.speech(.started, text: ""))
            }
            try await Task.sleep(for: .milliseconds(300 + rounds * 17))
            if app.session.linkState == .connected { connected += 1 }
            if kind == .drawings, paced { #expect(!app.session.drawings.isEmpty, "the flood must reach the core") }
            if kind == .transcripts, paced { #expect(!app.session.transcript.isEmpty, "the flood must reach the bar") }
            let ms = await press(app)
            slowest = max(slowest, ms)
            // Other programs may have kept this Mac busy, so it counts only if it happens again.
            if ms >= Self.limitMs { slow += 1 }
        }
        print("FLOOD \(kind.rawValue)\(paced ? ", paced" : ""), connected in \(connected) rounds: \(relay.count) messages, slowest stop \(Int(slowest.rounded(.up))) ms, \(slow) of \(rounds) too slow")
        #expect(slow < 2, "the slowest took \(slowest) ms")
        #expect(relay.count > 20 && !app.session.hasFailed)
        if paced { #expect(connected == rounds, "it must be a flood that the app puts up with") }
        app.session.shutDown()
    }
}
