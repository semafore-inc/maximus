import Foundation
import MaximusDemo
import MaximusKit
import Testing

private let measuredRounds = Int(ProcessInfo.processInfo.environment["MAXIMUS_MEASURE"] ?? "") ?? 0

/// Hears made-up words after so much sound, like the made-up speech recognition of the server.
@MainActor final class ScriptedHearing: WordHearing {
    var onWords: ((HeardWords) -> Void)?
    let isReady = true
    private let script: [(ms: Int, text: String)]
    private let finishMs: Int
    private var told = 0, samples = 0
    init(_ script: [(ms: Int, text: String)], finishMs: Int = 0) { (self.script, self.finishMs) = (script, finishMs) }
    func start() { (told, samples) = (0, 0) }
    func hear(_ new: [Float]) {
        samples += new.count
        while told < script.count, samples / 16 >= script[told].ms {
            told += 1
            onWords?(HeardWords(script[told - 1].text))
        }
    }
    func finish(_ reply: @escaping @MainActor (HeardWords) -> Void) {
        let all = HeardWords(script[script.count - 1].text)
        Task {
            try? await Task.sleep(for: .milliseconds(finishMs))
            reply(all)
        }
    }
    func stop() {}
}

/// Words that this Mac recognised, at a real server. It may be one that hears nothing itself.
@MainActor @Suite(.serialized, .enabled(if: RealServer.python != nil, RealServer.missing), .timeLimit(.minutes(5)))
struct SpokenWordsTests {
    private static let script = [(ms: 300, text: "make this"), (900, "make this a bar chart"), (1500, "make this a bar chart please")]
    private static let answers: JSONValue = .array(["wait"] + Array(repeating: .string(WholeApp.click("Bar") + "done \"It is a bar chart now.\""), count: 3))

    /// Sound in the pace of a real microphone.
    private func hear(_ app: WholeApp, ms: Int, loudness: Float, until isDone: () -> Bool = { false }) async throws {
        let start = ContinuousClock.now
        for n in 1...(ms / 20) where !isDone() {
            try await Task.sleep(until: start + .milliseconds(20 * n), clock: .continuous)
            app.microphone.hear(FakeMicrophone.hum(320, loudness: loudness))
        }
    }

    private func listening(_ app: WholeApp) async throws {
        try await app.connected()
        try await eventually {
            app.session.setMicrophone(on: true)
            return app.microphone.isOn && app.session.bar != .offline
        }
        try await hear(app, ms: 1400, loudness: 0.001)
    }

    @Test func anOrdinaryButtonWaitsForTheSentenceToEnd() async throws {
        let server = try await RealServer(["answers": Self.answers, "words": true])
        let app = WholeApp(try server.place, hearing: ScriptedHearing(Self.script))
        try await listening(app)
        try await hear(app, ms: 1400, loudness: 0.3) { app.world.chart == .bar }
        #expect(app.world.chart != .bar, "an ordinary button waits for the remaining words")
        try await hear(app, ms: 1000, loudness: 0.001)
        try await eventually { server.words.last?["final"]?.bool == true }
        try await eventually { app.world.chart == .bar }
        #expect(app.session.transcript.isEmpty)
        app.session.shutDown()
    }

    /// Here nothing in the test answers for the server.
    @Test func theServerSaysItselfThatItTakesWords() async throws {
        let server = try await RealServer(["answers": Self.answers])
        let app = WholeApp(try server.place, hearing: ScriptedHearing(Self.script))
        try await app.connected()
        try await eventually {
            app.session.setMicrophone(on: true)
            return app.microphone.isOn && app.session.bar != .offline || app.session.problem == app.session.cannotHear
        }
        try await hear(app, ms: 1400, loudness: 0.001)
        guard app.microphone.isOn else { return print("ITS OWN WORD FOR WORDS IS NOT TESTED: this server does not say that it takes them") }
        // How fast it is has a test of its own.
        try await hear(app, ms: 1600, loudness: 0.3)
        try await hear(app, ms: 1200, loudness: 0.001)
        try await eventually(within: 10) { app.world.chart == .bar }
        app.session.shutDown()
    }

    /// Otherwise "delete the" is a whole sentence for it.
    @Test func theServerHearsThatASentenceWasBrokenOff() async throws {
        let server = try await RealServer(["words": true])
        let app = WholeApp(try server.place, hearing: ScriptedHearing(Self.script))
        try await listening(app)
        // It hears 600 ms from before the first loud moment too, and the second part of the script comes after 900.
        try await hear(app, ms: 200, loudness: 0.3)
        app.session.setMicrophone(on: false)
        try await eventually { server.words.contains { $0["final"]?.bool == true } }
        let last = server.words.first { $0["final"]?.bool == true }
        guard let cut = last?["cut"]?.bool else { return print("BROKEN-OFF WORDS ARE NOT TESTED: this server does not know them") }
        #expect(cut && last?["words"] == "make this", "it was \(last?["words"]?.string ?? "nothing")")
        app.session.shutDown()
    }

    @Test func aServerThatDoesNotTakeWordsGetsNone() async throws {
        let server = try await RealServer(["words": false])
        let app = WholeApp(try server.place, hearing: ScriptedHearing(Self.script))
        try await app.connected()
        try await eventually {
            app.session.setMicrophone(on: true)
            return app.session.problem == app.session.cannotHear
        }
        #expect(!app.microphone.isOn && server.words.isEmpty)
        app.session.shutDown()
    }

    /// Both hear the same sound, and both recognise the same words after the same time. What is left is the way itself.
    @Test(.enabled(if: measuredRounds > 0, "set MAXIMUS_MEASURE to a number of rounds"), arguments: ["sound", "words"])
    func howLongItTakes(_ way: String) async throws {
        let speech: JSONValue = [[
            ["at_ms": 300, "pending": "make this"], ["at_ms": 900, "settled": "make this", "pending": " a bar chart"],
            ["at_ms": 1500, "settled": " a bar chart please"],
        ]]
        var first: [Double] = [], step: [Double] = [], end: [Double] = []
        for _ in 0..<measuredRounds {
            let server = try await RealServer(way == "sound" ? ["answers": Self.answers, "speech": speech] : ["answers": Self.answers, "words": true])
            guard way == "words" || server.hearsLiveWords else { return print("SOUND IS NOT MEASURED: this server does not recognise live speech") }
            let app = WholeApp(try server.place, hearing: way == "words" ? ScriptedHearing(Self.script) : nil)
            try await listening(app)
            let start = ContinuousClock.now
            var firstAt: ContinuousClock.Instant?, stepAt: ContinuousClock.Instant?
            let watch = Task {
                while !Task.isCancelled, firstAt == nil || stepAt == nil {
                    if firstAt == nil, !app.session.transcript.isEmpty { firstAt = .now }
                    if stepAt == nil, let done = app.input.performed.first { stepAt = done.at }
                    try? await Task.sleep(for: .milliseconds(1))
                }
            }
            try await hear(app, ms: 1700, loudness: 0.3)
            let silent = ContinuousClock.now
            let quiet = Task { try await hear(app, ms: 3000, loudness: 0.001) }
            try await eventually(within: 10) { app.session.transcript.isEmpty }
            end.append((ContinuousClock.now - silent) / .milliseconds(1))
            quiet.cancel()
            watch.cancel()
            if let firstAt { first.append((firstAt - start) / .milliseconds(1)) }
            if let stepAt { step.append((stepAt - start) / .milliseconds(1)) }
            app.session.shutDown()
            server.end()
        }
        func median(_ all: [Double]) -> Int { all.isEmpty ? -1 : Int(all.sorted()[all.count / 2]) }
        print("MEASURED \(way), \(measuredRounds) rounds: first word \(median(first)) ms, first step \(median(step)) ms (\(step.count)), end after silence \(median(end)) ms")
        #expect(first.count == measuredRounds && step.count == measuredRounds)
    }
}
