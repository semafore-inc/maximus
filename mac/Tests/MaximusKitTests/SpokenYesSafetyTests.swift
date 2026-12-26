import Foundation
import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// When a spoken yes does not count, and when it is taken back. The real core decides about a step on a made-up computer.
@MainActor struct SpokenYesSafetyTests {
    /// Writes down what the app tells the real core.
    private final class Listening: Core {
        private let core = RustCore()
        private(set) var events: [JSONValue] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            if let event = try? JSONValue(parsing: eventJSON) { events.append(event) }
            return core.handle(eventJSON, nowMs: nowMs)
        }
        var answers: [Bool] { events.filter { $0["event"]?.string == "approval" }.compactMap { $0["yes"]?.bool } }
        var speech: [String] { events.filter { $0["event"]?.string == "speech" }.compactMap { $0["state"]?.string } }
    }

    private let clock = ManualClock(), core = Listening(), world = PracticeWorld(), server = HostileServer()
    private let microphone = FakeMicrophone(), ear = MadeUpEar(), speakers = MadeUpSpeakers()
    private let session: Session

    init() {
        let computer = PracticeComputer(world: world, clock: clock)
        session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: server, clock: clock,
            destination: "test", answers: ear, sound: speakers)
        session.connect()
        server.onEvent?(.ready(["v": 1, "epoch": 1]))
        session.submit("Please start")
        session.setMicrophone(on: true)
        quiet(ms: 1500)
    }

    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) {
            microphone.hear((0..<320).map { $0.isMultiple(of: 2) ? level : -level })
            clock.advance(by: 20)
        }
    }
    private func quiet(ms: Int) { sound(0.001, ms: ms) }
    private func speak(ms: Int) { sound(0.2, ms: ms) }
    private func say(_ words: String) {
        speak(ms: 400)
        ear.says(words)
        quiet(ms: 520)
        ear.end(words)
    }
    /// The server wants to send a message, so the core asks.
    private func ask() {
        world.press("tab-Draft")
        world.set("priya@example.com", for: "to")
        server.task()
        server.click("a", on: "Send")
        quiet(ms: 1500)
    }

    @Test func aSpokenYesLetsTheStepRun() {
        ask()
        #expect(session.approval != nil && session.hearsYes)
        say("yes")
        quiet(ms: 1500)
        #expect(core.answers == [true] && world.sentTo.count == 1 && core.speech.isEmpty)
    }

    // MARK: What the Mac plays

    /// A web page could say yes to its own purchase.
    @Test func theMacsOwnSoundSaysNoYes() {
        speakers.isAloud = true
        ask()
        #expect(session.approval != nil && !session.hearsYes)
        say("yes")
        quiet(ms: 1500)
        #expect(core.answers.isEmpty && world.sentTo.isEmpty && session.approval != nil)
        speakers.isAloud = false
        quiet(ms: 1000)
        #expect(session.hearsYes, "the card follows")
        say("yes")
        #expect(core.answers == [true])
    }

    @Test func aNoCountsAlsoWhileTheMacPlaysSound() {
        speakers.isAloud = true
        ask()
        say("no")
        #expect(core.answers == [false])
    }

    /// It begins after the card came, and is over before the word is recognised.
    @Test func oneShortSoundIsEnough() {
        ask()
        #expect(session.hearsYes)
        speakers.isAloud = true
        speak(ms: 400)
        speakers.isAloud = false
        ear.says("yes")
        quiet(ms: 520)
        ear.end("yes")
        #expect(core.answers.isEmpty)
        quiet(ms: 1000)
        #expect(session.hearsYes)
    }

    /// Sound takes a moment from the program to the air and back in.
    @Test func whatWasPlayedJustBeforeSaysNoYesEither() {
        ask()
        speakers.isAloud = true
        quiet(ms: 300)
        speakers.isAloud = false
        quiet(ms: 200)
        say("yes")
        #expect(core.answers.isEmpty)
    }

    @Test func nobodyKnowsWhatTheMacPlaysSoNoYesCounts() {
        ask()
        speakers.isStuck = true
        quiet(ms: 1500)
        #expect(!session.hearsYes)
        say("yes")
        #expect(core.answers.isEmpty)
    }

    @Test func itOnlyLooksWhileAYesCouldBeSaid() {
        quiet(ms: 1000)
        #expect(speakers.looks == 0)
        ask()
        #expect(speakers.looks > 0)
        session.setMicrophone(on: false)
        let before = speakers.looks
        clock.advance(by: 2000)
        #expect(speakers.looks <= before + 1)
    }

    // MARK: A recogniser that was let go of

    enum Break: CaseIterable { case mute, device, password, crash }

    @Test(arguments: Break.allCases) func aYesCountsAfterTheHearingWasInterrupted(_ why: Break) {
        ask()
        #expect(session.hearsYes)
        switch why {
        case .mute: session.setMicrophone(on: false)
        case .device: microphone.onGap?()
        case .password: session.passwordField(focused: true)
        case .crash: ear.isReady = false
        }
        clock.advance(by: 300)
        if why != .device { #expect(!session.hearsYes, "the card does not promise what cannot be") }
        switch why {
        case .mute: session.setMicrophone(on: true)
        case .device: break
        case .password: session.passwordField(focused: false)
        case .crash: ear.isReady = true
        }
        quiet(ms: 1500)
        #expect(session.approval != nil && session.hearsYes)
        say("yes")
        #expect(core.answers == [true] && server.samples > 0)
    }

    /// The recogniser was still starting when the question came.
    @Test func theCardSaysSoOnceItCanBeAnsweredAloud() {
        ear.isReady = false
        ask()
        #expect(session.approval != nil && !session.hearsYes)
        ear.isReady = true
        quiet(ms: 300)
        #expect(session.hearsYes)
        say("yes")
        #expect(core.answers == [true])
    }

    // MARK: Going on after a yes

    /// "Yes ... but change the time." The step has not begun, so the core asks again.
    @Test func whoeverGoesOnTakesTheYesBack() {
        ask()
        say("yes")
        #expect(core.answers == [true] && world.sentTo.isEmpty)
        speak(ms: 100)
        #expect(core.speech == ["started"], "not only when the server has noticed it")
        speak(ms: 600)
        #expect(world.sentTo.isEmpty)
        server.onEvent?(.speech(.started, text: ""))
        #expect(core.speech == ["started"], "it is the same speech")
        server.onEvent?(.speech(.partial, text: "but change the time"))
        quiet(ms: 600)
        server.onEvent?(.speech(.ended, text: "but change the time"))
        quiet(ms: 3000)
        #expect(world.sentTo.isEmpty && session.approval != nil && core.answers == [true])
        #expect(core.speech.last == "ended")
    }

    /// A page could begin to play something as soon as its card is gone.
    @Test func soundThatBeginsAfterAYesDoesNotKeepItFromBeingTakenBack() {
        ask()
        say("yes")
        speakers.isAloud = true
        speak(ms: 100)
        #expect(core.answers == [true] && core.speech == ["started"])
        quiet(ms: 3000)
        #expect(world.sentTo.isEmpty && session.approval != nil)
    }

    /// It heard a noise before the yes, and has not said that this is over.
    @Test func whoeverGoesOnTakesTheYesBackAlsoIfTheServerStillListens() {
        ask()
        server.onEvent?(.speech(.started, text: ""))
        say("yes")
        speak(ms: 600)
        #expect(core.answers == [true] && core.speech == ["started", "started"] && world.sentTo.isEmpty)
        server.onEvent?(.speech(.ended, text: "but change the time"))
        quiet(ms: 3000)
        #expect(core.speech == ["started", "started", "ended"] && world.sentTo.isEmpty && session.approval != nil)
    }

    /// The server heard nothing in it, and never will. The question is there again.
    @Test func aNoiseAfterAYesOnlyAsksAgain() {
        ask()
        say("yes")
        speak(ms: 200)
        quiet(ms: 4000)
        #expect(core.speech == ["started", "ended"] && world.sentTo.isEmpty && session.approval != nil)
        say("yes")
        quiet(ms: 1500)
        #expect(world.sentTo.count == 1)
    }

    @Test func whatIsSaidAfterTheStepIsLeftToTheServer() {
        ask()
        say("yes")
        quiet(ms: 1500)
        #expect(world.sentTo.count == 1)
        speak(ms: 600)
        #expect(core.speech.isEmpty)
    }

    // MARK: A line for the lasting memory

    private func askAboutALine() {
        session.use(Memory(FakeFile()))
        server.onEvent?(.keep(["v": 1, "epoch": 1, "from": 1, "id": "k1", "text": "Mom is Mama in WhatsApp"]))
        quiet(ms: 1500)
    }

    @Test func aSpokenYesSavesALineUnderTheSameRules() {
        speakers.isAloud = true
        askAboutALine()
        #expect(session.approval?.isAboutMemory == true && !session.hearsYes)
        say("yes")
        #expect(core.answers.isEmpty && session.remembered == nil)
        speakers.isAloud = false
        quiet(ms: 1000)
        #expect(session.hearsYes)
        say("yes")
        #expect(core.answers == [true] && session.remembered != nil)
    }

    /// The step before it was turned down. Nothing about it can be taken back any more.
    @Test func aYesToALineIsNoneToTheStepBefore() {
        ask()
        say("no")
        quiet(ms: 1500)
        askAboutALine()
        #expect(session.approval?.isAboutMemory == true)
        say("yes")
        speak(ms: 100)
        #expect(core.answers == [false, true] && core.speech.isEmpty && world.sentTo.isEmpty)
    }
}
