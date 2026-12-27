import Foundation
import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// Somebody speaks, and the recogniser gives no word of it. The real core decides about the steps on a made-up computer.
@MainActor struct UnheardTests {
    private final class Listening: Core {
        private let core = RustCore()
        private(set) var events: [JSONValue] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            if let event = try? JSONValue(parsing: eventJSON) { events.append(event) }
            return core.handle(eventJSON, nowMs: nowMs)
        }
        func count(_ name: String) -> Int { events.filter { $0["event"]?.string == name }.count }
    }

    private let clock = ManualClock(), core = Listening(), world = PracticeWorld(), server = HostileServer()
    private let microphone = FakeMicrophone(), ear = MadeUpEar(), speakers = MadeUpSpeakers()
    private let session: Session

    init() {
        let computer = PracticeComputer(world: world, clock: clock)
        session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: server, clock: clock,
            destination: "test", hearing: ear, sound: speakers)
        session.connect()
        server.onEvent?(.ready(["v": 1, "epoch": 1, "words": true]))
    }

    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) {
            microphone.hear((0..<320).map { $0.isMultiple(of: 2) ? level : -level })
            clock.advance(by: 20)
        }
    }
    private func quiet(ms: Int) { sound(0.001, ms: ms) }
    private func listen() {
        session.setMicrophone(on: true)
        quiet(ms: 1500)
    }
    private func work() {
        session.submit("Please start")
        listen()
        server.task()
        quiet(ms: 200)
    }
    /// The server goes on with the newest request.
    private func goOn(rev: Int = 1) {
        server.task(rev: rev, ask: server.sent.compactMap { $0.payload["ask"]?.int }.last ?? 1)
        quiet(ms: 200)
    }
    /// The server wants to send a message, so the core asks.
    private func ask() {
        work()
        world.press("tab-Draft")
        world.set("priya@example.com", for: "to")
        server.click("a", on: "Send")
        quiet(ms: 1500)
    }
    /// Says something, and the recogniser gives this for it.
    private func say(_ words: String = "", ms: Int = 300, isCut: Bool = false) {
        sound(0.2, ms: ms)
        if !words.isEmpty { ear.says(words) }
        quiet(ms: 520)
        ear.end(words, isCut: isCut)
        quiet(ms: 100)
    }
    private var isTold: Bool { session.problem == Unheard.words }
    private var words: [JSONValue] { server.sent.filter { $0.track == "maximus.words" }.map(\.payload) }

    // MARK: A question

    @Test func aQuestionStaysAndThePersonIsTold() {
        ask()
        #expect(session.approval != nil && session.problem == nil)
        let sent = server.sent.count
        say()
        #expect(isTold && session.approval != nil && session.hearsYes)
        #expect(server.sent.count == sent && core.count("speech") == 0 && core.count("approval") == 0, "nothing leaves, and it is no answer")
        quiet(ms: 20_000)
        #expect(isTold, "it stays as long as the question")
        say("cancel")
        #expect(core.count("approval") == 1 && !isTold && world.sentTo.isEmpty)
    }

    @Test func aYesAfterItCounts() {
        ask()
        say()
        say("yes")
        quiet(ms: 1500)
        #expect(world.sentTo.count == 1 && !isTold)
    }

    /// A television in the room, or somebody who coughs.
    @Test func itComesOnceForAQuestion() {
        ask()
        say()
        session.clearProblem()
        for _ in 0..<20 { say() }
        #expect(session.problem == nil && session.approval != nil)
    }

    @Test func aKnockIsNoVoice() {
        ask()
        say(ms: 160)
        #expect(session.problem == nil)
        say(ms: 180)
        #expect(isTold)
    }

    @Test func aLongNoiseIsNobodyWhoAnswers() {
        ask()
        say(ms: 3600)
        #expect(session.problem == nil)
        say(ms: 3000)
        #expect(isTold)
    }

    @Test func whatTheMacPlaysIsNoVoice() {
        ask()
        speakers.isAloud = true
        say()
        #expect(session.problem == nil)
        // It ends in the middle.
        sound(0.2, ms: 200)
        speakers.isAloud = false
        sound(0.2, ms: 200)
        quiet(ms: 1000)
        ear.end("")
        #expect(session.problem == nil)
        quiet(ms: 1000)
        say()
        #expect(isTold)
    }

    @Test func nobodyIsToldAboutACardThatNobodySees() {
        ask()
        session.card(isSeen: false)
        say()
        #expect(session.problem == nil)
    }

    /// The person pressed the button while the recogniser was still at it, and the work goes on.
    @Test func anAnswerByButtonMeanwhileIsEnough() throws {
        work()
        say("send it to Priya")
        server.task(rev: 2)
        world.press("tab-Draft")
        world.set("priya@example.com", for: "to")
        server.click("a", on: "Send", rev: 2)
        quiet(ms: 1500)
        sound(0.2, ms: 300)
        session.answer(try #require(session.approval), yes: true)
        quiet(ms: 520)
        ear.end("")
        #expect(session.approval == nil && session.problem == nil)
    }

    @Test func itIsAlsoSaidIfTheQuestionChangedMeanwhile() {
        ask()
        sound(0.2, ms: 300)
        world.set("someone.else@example.com", for: "to")
        quiet(ms: 1500)
        #expect(session.approval != nil && session.approvalChanged)
        ear.end("")
        #expect(isTold && core.count("approval") == 0)
    }

    @Test func theLineGoesWithTheQuestion() throws {
        ask()
        say()
        session.answer(try #require(session.approval), yes: false)
        #expect(session.problem == nil)
    }

    /// Another line says more.
    @Test func aRecogniserThatFailedSaysSoItself() {
        ask()
        say(isCut: true)
        #expect(session.problem != nil && !isTold)
        say()
        #expect(session.problem != nil && !isTold)
    }

    // MARK: While Maximus works

    @Test func theWorkGoesOn() {
        work()
        #expect(session.bar == .working)
        say()
        #expect(isTold && session.bar == .working)
        #expect(words.map { $0["text"]?.string } == [""], "the server hears of a sentence without words, as before")
        server.click("b", on: "Bold")
        quiet(ms: 3000)
        #expect(server.sent.contains { $0.track == "maximus.result" && $0.payload["id"]?.string == "b" }, "a step is still carried out")
    }

    @Test func itGoesAgainWhileTheWorkGoesOn() {
        work()
        say()
        quiet(ms: Int(Unheard.showsForMs) - 500)
        #expect(isTold)
        quiet(ms: 600)
        #expect(session.problem == nil && session.bar == .working)
    }

    @Test func theNextRequestMaySayItAgain() {
        work()
        say()
        server.task(ask: server.sent.compactMap { $0.payload["ask"]?.int }.last ?? 1, state: "done")
        clock.advance(by: Unheard.apartMs)
        quiet(ms: 1500)
        #expect(session.bar != .working && session.problem == nil)
        session.submit("Please start again")
        goOn(rev: 2)
        #expect(session.bar == .working)
        say()
        #expect(isTold)
    }

    @Test func itComesOnceUntilTheWorkIsDone() {
        work()
        say()
        // The core gives up a request without a step after a minute. For longer work, see the test of `Unheard` below.
        for _ in 0..<4 {
            clock.advance(by: 9000)
            quiet(ms: 1500)
            goOn()
            say()
            #expect(session.bar == .working)
        }
        #expect(session.problem == nil)
    }

    @Test func whatTheMacPlaysDuringTheWorkIsNoVoice() {
        work()
        let before = speakers.looks
        speakers.isAloud = true
        say()
        #expect(session.problem == nil && speakers.looks > before)
        let after = speakers.looks
        quiet(ms: 2000)
        #expect(speakers.looks <= after + 1, "it looks only while somebody speaks")
    }

    @Test func aSoundThatNobodyKnowsAnythingAboutIsNoVoice() {
        speakers.isStuck = true
        work()
        say()
        #expect(session.problem == nil)
    }

    @Test func wordsAreEnough() {
        work()
        say("and make it bold")
        #expect(session.problem == nil)
    }

    @Test func stopTakesItAway() {
        work()
        say()
        #expect(isTold)
        session.stop()
        #expect(session.problem == nil)
    }

    /// Nothing waits for an answer and nothing goes on, so nothing was missed.
    @Test func withoutWorkNobodyIsTold() {
        listen()
        say()
        say()
        #expect(session.problem == nil)
    }

    // MARK: How often

    @Test func aNewQuestionMaySayItAgainAndWorkOnlyAfterAMinute() {
        var unheard = Unheard()
        func isNews(_ card: String?, _ ms: UInt64) -> Bool { unheard.isNews(card: card, nowMs: ms) }
        #expect(isNews("a", 0))
        #expect(!isNews("a", 100_000))
        #expect(isNews("b", 100_001))
        #expect(!isNews(nil, 160_000))
        #expect(isNews(nil, 160_001))
        #expect(!isNews(nil, 300_000), "the work is still the same")
        unheard.workIsOver()
        #expect(!isNews(nil, 220_000))
        #expect(isNews(nil, 220_001))
    }
}
