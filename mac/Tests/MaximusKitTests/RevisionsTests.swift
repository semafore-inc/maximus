import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// Which revisions are in play: what this copy is made of, what the server said, and what matters about the two.
@MainActor struct RevisionsTests {
    private static let older: JSONValue = ["semafore": "0.1.1", "rate": 1, "bytes": 262144, "areas": false]
    private static let newer: JSONValue = ["semafore": "0.2.0", "rate": 4, "bytes": 1_048_576, "areas": true]
    private static let told: JSONValue = [
        "server": "0.1.0", "revision": "def305f1c2ab", "model": ["name": "holo4", "provider": "models.example.com"], "check": false,
        "speech": "nemo: parakeet",
    ]
    private static let build = BuildRevisions(
        version: "1.3.0", commit: "7a543c0aaaaabbbbccccddddeeeeffff00001111", core: "0.1.0 (7a543c0aaaaa)",
        client: .built(protocolVersion: "1.0", revision: "3682637b"))

    private func about(_ build: BuildRevisions = build, revisions: JSONValue? = told, runtime: JSONValue? = newer) -> About {
        About(build: build, server: ServerRevisions(revisions: revisions, runtime: runtime))
    }

    // MARK: this copy

    @Test func theAppNamesItsVersionItsCommitTheCoreAndTheClient() {
        #expect(
            about().app.map(\.line) == [
                "Maximus: 1.3.0 (7a543c0aaaaa)", "Core: 0.1.0 (7a543c0aaaaa)", "Client library: protocol 1.0, revision 3682637b",
            ])
        #expect(about().notes.isEmpty)
    }

    @Test func aBuildFromTheSourceSaysWhatItDoesNotKnow() {
        let bare = BuildRevisions(info: ["CFBundleShortVersionString": "0"], core: nil, client: .built(protocolVersion: "1.0", revision: nil))
        #expect(
            About(build: bare, server: nil).app.map(\.line) == [
                "Maximus: not a released version (revision unknown)", "Core: revision unknown", "Client library: protocol 1.0, revision unknown",
            ])
    }

    @Test func theDescriptionOfTheAppIsRead() {
        let info: [String: Any] = ["CFBundleShortVersionString": "1.3.0", "MaximusCommit": "7a543c0aaaaabbbb", "MaximusClient": "3682637b"]
        let read = BuildRevisions(info: info, core: "0.1.0 (x)", client: .built(protocolVersion: "1.0", revision: BuildRevisions.clientRevision(in: info)))
        #expect(read.version == "1.3.0")
        #expect(read.commit == "7a543c0aaaaabbbb")
        #expect(read.client == .built(protocolVersion: "1.0", revision: "3682637b"))
        #expect(BuildRevisions(info: ["MaximusCommit": 7], core: nil, client: .none).commit == nil)
    }

    @Test func aCopyWithoutTheClientSaysSoInPlainWords() {
        var build = Self.build
        build.client = .none
        let about = About(build: build, server: nil)
        #expect(about.app.last?.line == "Client library: built without it")
        #expect(about.notes == ["This copy of Maximus was built without the client library, so it cannot connect to a server."])
        #expect(about.server.isEmpty)
    }

    // MARK: the server

    @Test func everythingThatTheServerSaidIsShown() {
        #expect(
            about().server.map(\.line) == [
                "Server: 0.1.0 (def305f1c2ab)", "Live connection: semafore 0.2.0, 4 pictures a second, of at most 1024 KiB, only what changed",
                "Action model: holo4 at models.example.com", "Checking model: none", "Speech recogniser: nemo: parakeet",
            ])
    }

    @Test func aServerWithTheOlderScreenRuntimeIsSaidInPlainWords() {
        let about = about(runtime: Self.older)
        #expect(about.server[1].line == "Live connection: semafore 0.1.1, 1 picture a second, of at most 256 KiB, always whole")
        #expect(
            about.notes == [
                "This server uses semafore 0.1.1, which takes 1 picture a second, always whole. A newer one takes 4 a second, and only what changed."
            ])
    }

    @Test func aServerThatSaysNothingIsAnOlderOne() {
        let silent = about(revisions: nil, runtime: nil)
        #expect(silent.server.isEmpty)
        #expect(
            silent.notes == [
                "This server does not say which revisions it runs, so it is older than this app.",
                "This server does not say which version of semafore it uses, so it is an older one.",
            ])
        #expect(about(revisions: nil, runtime: Self.older).notes.count == 2)
    }

    @Test func withoutAConnectionNothingIsKnownAboutTheServer() {
        let about = About(build: Self.build, server: nil)
        #expect(about.server.isEmpty)
        #expect(about.notes == ["Not connected to a server, so nothing is known about it."])
    }

    @Test func whatAServerSaysIsShownAsShortTextAndNothingElse() {
        let odd: JSONValue = ["server": ["x"], "revision": .string("a\u{1b}[31mb\nc" + String(repeating: "x", count: 500)), "model": "holo4", "check": 3, "speech": ["a": 1]]
        let lines = about(revisions: odd, runtime: ["semafore": 2, "rate": "many"]).server.map(\.line)
        #expect(lines.allSatisfy { $0.count < 200 && !$0.contains("\n") && !$0.contains("\u{1b}") })
        #expect(lines.contains("Action model: not said"))
        #expect(lines.contains("Speech recogniser: not said"))
    }

    // MARK: the summary

    @Test func theSummaryIsAllOfItAsText() {
        #expect(
            about(runtime: Self.older).summary == """
                Maximus: 1.3.0 (7a543c0aaaaa)
                Core: 0.1.0 (7a543c0aaaaa)
                Client library: protocol 1.0, revision 3682637b
                Server: 0.1.0 (def305f1c2ab)
                Live connection: semafore 0.1.1, 1 picture a second, of at most 256 KiB, always whole
                Action model: holo4 at models.example.com
                Checking model: none
                Speech recogniser: nemo: parakeet
                Note: This server uses semafore 0.1.1, which takes 1 picture a second, always whole. A newer one takes 4 a second, and only what changed.
                """)
    }

    // MARK: the session keeps what the server said

    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) {}
        func send(_ frame: CapturedFrame) {}
        func send(samples: [Float]) {}
        func drop(_ why: Dropping) {}
    }

    @Test func theSessionKeepsWhatTheServerSaidAndTheCoreGetsNoneOfIt() {
        let (clock, core, link) = (ManualClock(), Recorder(), Link())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: core, screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: link, clock: clock,
            destination: "test")
        #expect(session.serverRevisions == nil)
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1, "revisions": Self.told, "runtime": Self.older]))
        #expect(session.serverRevisions == ServerRevisions(revisions: Self.told, runtime: Self.older))
        #expect(session.serverRevisions?.model == .init(name: "holo4", provider: "models.example.com"))
        let ready = core.events.last { $0["event"]?.string == "ready" }
        #expect(ready?["message"]?["revisions"] == nil)
        #expect(ready?["message"]?["runtime"] == nil)
        link.onEvent?(.connection(up: false))
        #expect(session.serverRevisions == nil, "another connection may lead to another server")
    }

    // MARK: the core

    @Test func theCoreSaysWhichRevisionItIs() {
        let said = RustCore.revision
        #expect(said.hasPrefix("0."))
        #expect(said.hasSuffix(")"))
        #expect(said.contains(" ("))
    }
}
