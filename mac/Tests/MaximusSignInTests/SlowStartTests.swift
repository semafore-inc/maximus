import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import Testing

@testable import MaximusSignIn

/// The person's own app at Semafore after a quiet time: a machine has to start first, and the platform holds the caller meanwhile.
/// Everything here is real but the network, the platform and the time.
@MainActor struct SlowStartTests {
    /// Made up. It is ready at a certain time, whoever calls.
    @MainActor private final class Platform {
        let clock: ManualClock
        var readyAt: UInt64 = .max
        /// It turns everybody away at once.
        var refusal: WireEvent?
        /// So many calls get lost on the way, and nobody hears of it.
        var lost = 0
        var calls: [Call] = []
        var sent: [String] { calls.flatMap(\.sent) }
        init(_ clock: ManualClock) { self.clock = clock }
    }

    /// Says what `SemaforeWire` says, at the same times.
    @MainActor private final class Call: Wire {
        var onEvent: ((WireEvent) -> Void)?
        private(set) var isClosed = false, sent: [String] = []
        private var isIn = false
        private let platform: Platform, isLost: Bool
        init(_ platform: Platform) {
            (self.platform, isLost) = (platform, platform.calls.count < platform.lost)
            platform.calls.append(self)
        }

        func open(picturesAfter last: Int) {
            let now = platform.clock.nowMs
            if let refusal = platform.refusal { return at(now + 200) { $0.onEvent?(refusal) } }
            at(now + 4000) { $0.onEvent?(.starting) }
            if !isLost { at(max(now + 100, platform.readyAt)) { $0.letIn() } }
            at(now + ServerWait.longestHoldMs) { $0.onEvent?(.waiting(.held(isLong: true), askAgain: 1)) }
        }
        private func at(_ ms: UInt64, _ act: @escaping @MainActor (Call) -> Void) {
            guard ms != .max else { return }
            platform.clock.at(ms) { [weak self] in
                if let self, !isClosed, !isIn { act(self) }
            }
        }
        private func letIn() {
            isIn = true
            onEvent?(.opened(WireLimits(picturesPerSecond: 1, pictureBytes: 100_000)))
            onEvent?(.message(topic: "maximus.ready", ["v": 1, "epoch": 1]))
        }
        func close() { isClosed = true }

        func send(track: String, _ message: JSONValue) throws(WireError) { if let text = message["text"]?.string { sent.append(text) } }
        func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool { true }
        func send(sound: [Float]) throws(WireError) {}
        let needsWhole = false, hasPicture = false, hasSound = false, lastPicture = 0
        func takeBackPicture() -> Bool { false }
        func takeBackSound() -> Bool { false }
    }

    private let clock: ManualClock
    private let platform: Platform
    private let session: Session

    init() {
        let clock = ManualClock(), platform = Platform(clock)
        (self.clock, self.platform) = (clock, platform)
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let connection = ServerConnection(clock: clock, hasLimit: true, spread: { 1 }) { Call(platform) }
        session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer,
            link: UseLink(connection, entry: Door(), staying: Staying(isLive: false, quietMs: 300_000), clock: clock), clock: clock,
            destination: "test")
        session.connect()
    }
    private func pass(seconds: Int) { for _ in 0..<seconds { clock.advance(by: 1000) } }
    private func ask(readyAfter seconds: UInt64?) {
        if let seconds { platform.readyAt = clock.nowMs + seconds * 1000 }
        session.submit("Make it a bar chart")
    }
    private let request = "Make it a bar chart"

    @Test(arguments: [80, 100, 145] as [UInt64]) func theRequestRunsOnceTheMachineIsThere(_ seconds: UInt64) {
        ask(readyAfter: seconds)
        pass(seconds: 5)
        #expect(session.words.headline == "Waiting for Semafore. If Maximus has to start there, this can take up to 2 minutes")
        #expect(session.words.state == "Waiting" && session.words.buttons == [.stop, .settings])
        pass(seconds: Int(seconds) - 6)
        #expect(session.linkState == .waiting(.held(isLong: seconds > 124)) && platform.sent.isEmpty)
        pass(seconds: 2)
        #expect(session.linkState == .connected && platform.calls.count == 1, "nobody hung up")
        #expect(platform.sent.count { $0 == request } == 1 && session.problem == nil)
    }

    /// The machine runs, but the first call gets lost. The next one still brings the request.
    @Test func aCallThatDiesWithoutAWordCostsNoRequest() {
        platform.lost = 1
        ask(readyAfter: 0)
        pass(seconds: 149)
        #expect(session.linkState == .waiting(.held(isLong: true)) && platform.calls.count == 1)
        pass(seconds: 4)
        #expect(session.linkState == .connected && platform.calls.count == 2)
        #expect(platform.sent.count { $0 == request } == 1 && session.problem == nil)
    }

    /// Who asked so long ago may be doing something else by now. The words are back in the field, so that one press sends them.
    @Test func aRequestThatIsTooOldGivesItsWordsBack() {
        ask(readyAfter: 200)
        pass(seconds: 202)
        #expect(session.linkState == .connected && platform.calls.count == 2)
        #expect(!platform.sent.contains(request) && session.unfinished == request)
    }

    @Test(arguments: [2, 60, 140]) func stopEndsTheWaitAndTheRequest(after seconds: Int) {
        ask(readyAfter: 170)
        pass(seconds: seconds)
        session.stop()
        #expect(platform.calls.count == 1 && platform.calls[0].isClosed && session.linkState == .resting)
        pass(seconds: 200)
        #expect(platform.calls.count == 1)
        session.submit("Open the report")
        pass(seconds: 2)
        #expect(platform.sent.contains("Open the report") && !platform.sent.contains(request))
    }

    /// Nobody waits for minutes to hear that waiting does not help.
    @Test(arguments: [
        WireEvent.refused("Your key was not accepted."), .refused("There is no such app."), .waiting(.full, askAgain: nil),
    ]) func aRealRefusalShowsAtOnce(_ refusal: WireEvent) {
        platform.refusal = refusal
        ask(readyAfter: nil)
        pass(seconds: 1)
        switch refusal {
        case .refused(let why): #expect(session.linkState == .refused(why) && session.words.headline == why)
        default: #expect(session.linkState == .waiting(.full) && session.words.headline == ServerWait.full.words)
        }
    }

    @Test func aMachineThatNeverStartsIsNotWaitedForWithoutAnEnd() {
        ask(readyAfter: nil)
        pass(seconds: 235)
        #expect(session.words.state == "Waiting" && platform.calls.count == 2)
        pass(seconds: 15)
        #expect(session.words.headline == ServerWait.held(isLong: true).overWords && platform.calls.allSatisfy(\.isClosed))
        pass(seconds: 3600)
        #expect(platform.calls.count == 2)
    }
}
