import Foundation
import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// Finds Maximus's own bar for as long as macOS would, and then what was below it.
@MainActor private final class BarInTheWay: TargetReading {
    private let below: PracticeComputer
    private let clock: ManualClock
    private let until: UInt64
    private(set) var reads = 0
    var field: CGRect?
    init(below: PracticeComputer, clock: ManualClock, for ms: UInt64) { (self.below, self.clock, until) = (below, clock, clock.nowMs + ms) }

    func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
        reads += 1
        guard clock.nowMs < until else {
            return below.read(check) { [field] reading in
                var reading = reading
                reading.field = field
                reply(reading)
            }
        }
        reply(ControlReading(at: Place(found: true, label: "Bar", role: "AXGroup", app: "Maximus", own: true)))
    }
}

/// Nothing makes a person wait without a reason, and the microphone hears them the whole time.
@MainActor struct QuickTests {
    private let clock = ManualClock()
    private let server = HostileServer()
    private let microphone = FakeMicrophone()

    private func session(speed: ActionSpeed = .fast, barStaysFor ms: UInt64 = 0) -> (Session, PracticeComputer, BarInTheWay) {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let bar = BarInTheWay(below: computer, clock: clock, for: ms)
        let session = Session(
            core: RustCore(settings: AppSettings().core), screen: FakeScreen(), microphone: microphone, targets: bar,
            input: computer, link: server, clock: clock, destination: "a test", speed: speed)
        server.onEvent?(.link(.connected))
        session.connect()
        server.onEvent?(.ready(.object(["v": 1, "epoch": 1, "resumed": true, "live": true])))
        return (session, computer, bar)
    }
    private func ask(_ session: Session) {
        session.submit("Please start")
        server.task()
        server.click("a", on: "Bar")
    }

    @Test(arguments: [(ActionSpeed.fast, 0), (.balanced, 90), (.deliberate, 400)] as [(ActionSpeed, UInt64)])
    func aClickWaitsForNothingButTheCursor(_ speed: ActionSpeed, _ ms: UInt64) {
        let (session, computer, _) = session(speed: speed)
        ask(session)
        if ms > 0 {
            clock.advance(by: ms - 1)
            #expect(computer.performed.isEmpty)
            clock.advance(by: 1)
        } else {
            clock.advance(by: 0)
        }
        #expect(computer.performed.count == 1)
    }

    /// Before a step on a point, the bar left that point already. The core hears nothing of the place.
    @Test func theBarHearsWhereMaximusTypes() {
        let (session, _, bar) = session()
        var fields: [CGRect] = []
        session.onField = { fields.append($0) }
        bar.field = CGRect(x: 10, y: 20, width: 300, height: 24)
        ask(session)
        clock.advance(by: 0)
        #expect(bar.reads == 1 && fields.isEmpty)
        server.act("b", ["kind": "key", "keys": ["tab"]])
        clock.advance(by: 0)
        #expect(bar.reads == 2 && fields == [CGRect(x: 10, y: 20, width: 300, height: 24)])
    }

    @Test func aFieldThatOnlyMovesIsTheSameControl() {
        let reading = ControlReading(at: Place(found: true, label: "To", role: "AXTextField", app: "Mail"))
        var moved = reading
        moved.field = CGRect(x: 10, y: 20, width: 300, height: 24)
        #expect(moved.withoutWindow == reading.withoutWindow, "or its card would end with \"This control changes all the time\"")
    }

    @Test func aBarThatMovedAwayAtOnceCostsNothing() {
        let (session, computer, bar) = session()
        session.onAim = { points, _ in !points.isEmpty }
        ask(session)
        clock.advance(by: 0)
        #expect(computer.performed.count == 1 && bar.reads == 1)
    }

    @Test func aBarThatMacOSStillFindsIsLookedAtAgain() {
        let (session, computer, _) = session(barStaysFor: 40)
        session.onAim = { points, _ in !points.isEmpty }
        ask(session)
        clock.advance(by: 39)
        #expect(computer.performed.isEmpty && server.statuses("a").isEmpty, "the bar is never what is clicked")
        clock.advance(by: Session.lookAgainMs)
        #expect(computer.performed.count == 1)
    }

    /// The core hears of it, so nobody waits for ever.
    @Test func aBarThatStaysIsNotClicked() {
        let (session, computer, _) = session(barStaysFor: 60_000)
        session.onAim = { points, _ in !points.isEmpty }
        ask(session)
        clock.advance(by: Session.makeWayMs + Session.lookAgainMs)
        #expect(computer.performed.isEmpty && !server.statuses("a").isEmpty)
    }

    @Test func stopEndsLookingAgain() {
        let (session, computer, bar) = session(barStaysFor: 100)
        session.onAim = { points, _ in !points.isEmpty }
        ask(session)
        clock.advance(by: 20)
        session.stop()
        let before = bar.reads
        clock.advance(by: 1000)
        #expect(bar.reads == before && computer.performed.isEmpty)
    }

    @Test func workGoesOnSoonAfterThePersonsLastMove() {
        let (session, computer, _) = session()
        session.submit("Please start")
        server.task()
        session.personUsed(.mouse)
        server.click("a", on: "Bar")
        clock.advance(by: 740)
        #expect(computer.performed.isEmpty, "the person has the mouse")
        clock.advance(by: 20)
        #expect(computer.performed.count == 1)
    }

    /// Files from before had these in them, and would have kept the longer waits.
    @Test func anOldSettingsFileBringsNoOldWaitsBack() throws {
        let old = Data(#"{"resumeAfterMs": 1500, "editWaitMs": 400, "corner": "left"}"#.utf8)
        #expect(try JSONDecoder().decode(AppSettings.self, from: old).core["resume_after_ms"]?.int == 750)
    }

    @Test func theMicrophoneStaysOpenWhileMaximusWorks() {
        let (session, computer, _) = session(speed: .deliberate)
        session.setMicrophone(on: true)
        microphone.hear()
        func isHeard() -> Bool {
            let before = server.samples
            microphone.hear(FakeMicrophone.hum(320))
            return microphone.isOn && session.microphone == .on && server.samples == before + 320
        }
        #expect(isHeard())
        session.submit("Please start")
        server.task()
        #expect(isHeard(), "a request is under way")
        server.click("a", on: "Bar")
        #expect(isHeard(), "the cursor is on its way")
        clock.advance(by: 400)
        #expect(computer.performed.count == 1 && isHeard(), "a step was done")
        session.personUsed(.mouse)
        #expect(isHeard(), "the person has the mouse")
        clock.advance(by: 1000)
        server.task(state: "done")
        #expect(isHeard(), "the work is over")
    }
}
