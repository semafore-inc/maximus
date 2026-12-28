import Foundation
import MaximusDemo
@testable import MaximusKit
import MaximusRustCore
import Testing

/// How long work waits for the person, and what waits while they write to Maximus.
@MainActor struct PersonPauseTests {
    private final class Told {
        var at: [UInt64] = []
        var sources: [InputSource] = []
    }

    private func pause() -> (PersonPause, ManualClock, Told) {
        let (clock, told) = (ManualClock(), Told())
        let pause = PersonPause(clock: clock) { [clock] in
            told.at.append(clock.nowMs)
            told.sources.append($0)
        }
        return (pause, clock, told)
    }

    /// The core carries on this long after it was told last.
    private let short = PauseTimes.afterPointerMs

    @Test func aPointerMoveIsToldOnceAndKeepsTheShortWait() {
        let (pause, clock, told) = pause()
        pause.used(.pointer)
        clock.advance(by: 10_000)
        #expect(told.at == [0] && told.sources == [.mouse])
    }

    @Test(arguments: [PersonAct.typing, .click])
    func typingAndAClickAreToldAgainUntilTheLongWaitIsOver(_ act: PersonAct) throws {
        let (pause, clock, told) = pause()
        clock.advance(by: 100)
        pause.used(act)
        clock.advance(by: 10_000)
        let last = try #require(told.at.last)
        #expect(last + short == 100 + PauseTimes.afterWorkMs, "the core goes on when the long wait ends, not before and not after")
        #expect(zip(told.at, told.at.dropFirst()).allSatisfy { $1 - $0 < short }, "never so far apart that the core goes on in between")
        #expect(Set(told.sources) == [act == .typing ? .key : .mouse])
    }

    @Test func aPointerMoveAfterTypingDoesNotShortenTheWait() throws {
        let (pause, clock, told) = pause()
        pause.used(.typing)
        clock.advance(by: 200)
        pause.used(.pointer)
        clock.advance(by: 10_000)
        #expect(try #require(told.at.last) + short == PauseTimes.afterWorkMs)
    }

    @Test func keysWaitWhileThereIsADraftAndGoOnceItIsCleared() throws {
        let (pause, clock, told) = pause()
        #expect(!pause.holdsKeys() && told.at.isEmpty, "nobody is writing")
        pause.draft(isEmpty: false)
        #expect(pause.holdsKeys())
        clock.advance(by: 60_000)
        #expect(pause.holdsKeys(), "a draft has no age")
        #expect(try #require(told.at.last) + short > clock.nowMs, "the core was told all along")
        pause.draft(isEmpty: true)
        #expect(pause.holdsKeys(), "the person may be about to write something else")
        clock.advance(by: PauseTimes.afterDraftMs)
        #expect(!pause.holdsKeys())
        let count = told.at.count
        clock.advance(by: 10_000)
        #expect(told.at.count == count, "nothing holds the core any longer")
    }

    @Test func sendingTheDraftLetsTheKeysGoAtOnce() {
        let (pause, clock, told) = pause()
        pause.draft(isEmpty: false)
        #expect(pause.holdsKeys())
        clock.advance(by: 3000)
        // The field is emptied first, and then its words are sent.
        pause.draft(isEmpty: true)
        pause.sent()
        #expect(!pause.holdsKeys())
        let count = told.at.count
        clock.advance(by: 10_000)
        #expect(told.at.count == count)
    }

    @Test func resumeCountsForMoreThanADraftThatLiesThere() {
        let (pause, clock, told) = pause()
        pause.draft(isEmpty: false)
        #expect(pause.holdsKeys())
        pause.carryOn()
        #expect(!pause.holdsKeys())
        let count = told.at.count
        clock.advance(by: 10_000)
        #expect(told.at.count == count)
        pause.draft(isEmpty: false)
        #expect(pause.holdsKeys(), "they write again")
    }
}

/// The same with the real core and a practice computer.
@MainActor struct WritingTests {
    private let typing: [String: JSONValue] = ["kind": "type", "text": "Hi", "target": ["label": "Notes", "role": "text area"]]

    /// A rig whose bar has the keyboard, and counts how often it was asked to let go of it.
    private final class Bar {
        let keyboard = OwnKeyboard()
        var asked = 0
    }

    private func rig() -> (Session, HostileServer, PracticeWorld, ManualClock, Bar) {
        let (clock, world, server, bar) = (ManualClock(), PracticeWorld(), HostileServer(), Bar())
        let computer = PracticeComputer(world: world, clock: clock)
        bar.keyboard.isHeld = true
        // The session keeps the keyboard, and the keyboard this. The bar itself may be gone when a test does not look at it.
        bar.keyboard.onGiveUp = { [weak bar, keyboard = bar.keyboard] in
            bar?.asked += 1
            keyboard.isHeld = false
        }
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: server,
            clock: clock, destination: "test", speed: .fast, keyboard: bar.keyboard)
        session.connect()
        session.submit("Please start")
        server.task()
        return (session, server, world, clock, bar)
    }

    /// Steps go to the app that was in front, and the person can go on there. A second Return right after the first must not.
    @Test func aSentRequestGivesTheKeyboardBack() {
        let (session, _, _, clock, bar) = rig()
        clock.advance(by: Session.keepsKeyboardMs - 1)
        #expect(bar.asked == 0 && bar.keyboard.isHeld)
        clock.advance(by: 1)
        #expect(bar.asked == 1 && !bar.keyboard.isHeld)
        withExtendedLifetime(session) {}
    }

    @Test func aReturnThatIsStillDownKeepsTheKeyboard() {
        let (session, _, _, clock, bar) = rig()
        var isDown = true
        bar.keyboard.isReturnDown = { isDown }
        clock.advance(by: 2000)
        #expect(bar.asked == 0, "it would go on in the other app")
        isDown = false
        clock.advance(by: 200)
        #expect(bar.asked == 1)
        withExtendedLifetime(session) {}
    }

    @Test func whoeverWritesOnKeepsTheKeyboard() {
        let (session, _, _, clock, bar) = rig()
        session.draft(isEmpty: false)
        clock.advance(by: 2000)
        #expect(bar.asked == 0 && bar.keyboard.isHeld)
    }

    private func controls(_ server: HostileServer) -> [String] {
        server.sent.filter { $0.track == "maximus.control" }.compactMap { $0.payload["event"]?.string }
    }

    @Test func aTextStepWaitsForTheDraftAndAClickBeforeItGoesOn() {
        let (session, server, world, clock, bar) = rig()
        session.draft(isEmpty: false)
        server.click("a", on: "notes")
        server.act("b", typing)
        clock.advance(by: 20_000)
        #expect(server.statuses("a") == ["done"], "a click needs no keyboard")
        #expect(server.statuses("b").isEmpty, "it waits, and has not failed")
        #expect((world.text["notes"] ?? "").isEmpty)
        #expect(bar.asked == 0 && bar.keyboard.isHeld, "the bar keeps the keyboard, so the draft is not typed into")
        #expect(controls(server).contains("takeover"), "the server knows that the person is busy")
        #expect(session.bar == .paused)
    }

    @Test func clearingTheDraftLetsTheTextStepGo() {
        let (session, server, world, clock, bar) = rig()
        session.draft(isEmpty: false)
        server.click("a", on: "notes")
        server.act("b", typing)
        clock.advance(by: 20_000)
        session.draft(isEmpty: true)
        clock.advance(by: PauseTimes.afterDraftMs + PauseTimes.afterPointerMs + 2000)
        #expect(server.statuses("b") == ["done"])
        #expect(world.text["notes"] == "Hi")
        #expect(bar.asked > 0, "only now")
        #expect(controls(server).last == "resume")
    }

    @Test func aSentCorrectionThatOvertakesTheStepDropsIt() {
        let (session, server, world, clock, _) = rig()
        session.draft(isEmpty: false)
        server.click("a", on: "notes")
        server.act("b", typing)
        clock.advance(by: 20_000)
        session.draft(isEmpty: true)
        session.submit("No, write Hello instead")
        server.task(rev: 2, ask: 2)
        clock.advance(by: 20_000)
        #expect((world.text["notes"] ?? "").isEmpty, "the step was for what they asked before")
        #expect(!server.statuses("b").contains("done"))
    }

    @Test func aSentDraftThatChangesNothingLetsTheStepGo() {
        let (session, server, world, clock, _) = rig()
        session.draft(isEmpty: false)
        server.click("a", on: "notes")
        server.act("b", typing)
        clock.advance(by: 20_000)
        session.draft(isEmpty: true)
        session.submit("Thanks")
        clock.advance(by: 5000)
        #expect(world.text["notes"] == "Hi")
    }

    @Test func withNoDraftNothingWaits() {
        let (session, server, world, clock, bar) = rig()
        server.click("a", on: "notes")
        server.act("b", typing)
        clock.advance(by: 5000)
        #expect(world.text["notes"] == "Hi" && bar.asked > 0)
        #expect(!controls(server).contains("takeover") && session.bar != .paused)
    }

    /// The core carries on 750 ms after it heard of the person last. For typing that is too soon.
    @Test(arguments: [(PersonAct.pointer, PauseTimes.afterPointerMs), (.typing, PauseTimes.afterWorkMs), (.click, PauseTimes.afterWorkMs)])
    func workGoesOnAfterAWaitThatFitsWhatThePersonDid(_ act: PersonAct, _ wait: UInt64) {
        let (session, server, _, clock, _) = rig()
        session.apply(AppSettings())
        session.personDid(act)
        server.click("a", on: "Bar")
        clock.advance(by: wait - 50)
        #expect(server.statuses("a").isEmpty, "they may not be done yet")
        clock.advance(by: 2000)
        #expect(server.statuses("a") == ["done"])
    }
}
