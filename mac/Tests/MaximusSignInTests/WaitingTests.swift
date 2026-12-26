import MaximusDemo
import MaximusKit
import MaximusRustCore
import Testing

@testable import MaximusSignIn

/// A server that starts for a while, is lost or refuses: what was asked for stays, and nobody listens for nobody.
@MainActor struct WaitingTests {
    private let clock = ManualClock()
    private let inner = Inner()
    private let microphone = FakeMicrophone()
    private let session: Session

    init() {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: microphone, targets: computer, input: computer,
            link: UseLink(inner, entry: Door(), staying: Staying(isLive: false, quietMs: 300_000), clock: clock), clock: clock, destination: "test")
        session.connect()
        session.listen()
    }
    private func pass(seconds: UInt64) { clock.advance(by: seconds * 1000) }
    private func ready() {
        inner.comeUp()
        inner.onEvent?(.ready(["v": 1, "epoch": 1]))
    }
    private var isOn: Bool { session.microphone == .on && microphone.isOn }

    @Test(arguments: [60, 90, 150] as [UInt64]) func aRequestFromTheBeginningOfAStartIsSent(_ seconds: UInt64) {
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: 2))
        pass(seconds: seconds)
        ready()
        #expect(inner.sent.contains("Make it a bar chart") && session.problem == nil && session.isBusy)
    }

    /// Only the newest one counts, however long both of them waited.
    @Test func whatWasAskedBeforeItIsNotSent() {
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: 2))
        pass(seconds: 20)
        session.submit("Open the report")
        pass(seconds: 90)
        ready()
        #expect(inner.sent.contains("Open the report") && !inner.sent.contains("Make it a bar chart"))
    }

    @Test func aRequestThatIsTooOldGivesItsWordsBack() {
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: 9))
        pass(seconds: 400)
        ready()
        #expect(!inner.sent.contains("Make it a bar chart") && session.unfinished == "Make it a bar chart")
    }

    @Test(arguments: [false, true]) func aLostServerClosesTheMicrophone(_ isRefused: Bool) {
        session.getReady()
        ready()
        #expect(isOn)
        if isRefused {
            inner.refuse("The key does not count any more")
            inner.onEvent?(.connection(up: false))
        } else {
            inner.lose()
        }
        #expect(session.microphone == .off && !microphone.isOn, "nobody would hear it")
        if isRefused { session.connect() }
        ready()
        #expect(isOn, "it comes back by itself")
    }

    @Test func talkWithALostServerOpensNothing() {
        session.getReady()
        ready()
        inner.lose()
        session.setMicrophone(on: true)
        #expect(!microphone.isOn && inner.needs.last == .listening)
        ready()
        #expect(isOn)
    }

    @Test func talkAfterARefusalIsANewTry() {
        session.getReady()
        inner.refuse("The key does not count any more")
        let before = inner.connects
        session.setMicrophone(on: true)
        #expect(inner.connects == before + 1 && isOn, "the first words wait for the connection")
    }

    /// Whoever stops a start wants no other one, and a noise is no wish.
    @Test(arguments: [false, true]) func stopDuringAStartStaysStopped(_ isWaiting: Bool) {
        session.setMicrophone(on: true)
        if isWaiting { inner.wait(.starting(minutes: 2)) }
        session.stop()
        #expect(session.linkState == .resting && !microphone.isOn)
        let before = inner.connects
        microphone.hear()
        session.listen()
        microphone.hear()
        pass(seconds: 100)
        #expect(inner.connects == before && !microphone.isOn)
        session.submit("Make it a bar chart")
        ready()
        #expect(isOn, "the next request brings it back")
    }

    @Test func talkAfterSuchAStopCounts() {
        session.submit("Make it a bar chart")
        session.stop()
        session.setMicrophone(on: true)
        #expect(isOn && inner.connects == 2)
    }

    /// While it is connected, Stop ends the work and not the listening.
    @Test func stopDuringWorkKeepsTheMicrophone() {
        session.submit("Make it a bar chart")
        ready()
        inner.task("working")
        session.stop()
        #expect(isOn)
    }
}
