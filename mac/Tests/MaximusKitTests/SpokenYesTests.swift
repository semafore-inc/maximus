import Foundation
import MaximusDemo
import Testing

@testable import MaximusKit

/// Hears only what a test says it hears.
@MainActor private final class MadeUpEar: WordHearing {
    var onWords: ((HeardWords) -> Void)?
    var isReady = true
    private(set) var starts = 0, heard = 0
    private var reply: ((HeardWords) -> Void)?
    /// All that anybody ever waited for, as from a recogniser that answers late.
    private(set) var late: [(HeardWords) -> Void] = []
    var isAsked: Bool { reply != nil }
    func start() { (starts, reply) = (starts + 1, nil) }
    func hear(_ samples: [Float]) { heard += samples.count }
    func finish(_ reply: @escaping @MainActor (HeardWords) -> Void) {
        self.reply = reply
        late.append(reply)
    }
    func stop() { reply = nil }
    func end(_ words: String, isCut: Bool = false) {
        let last = reply
        reply = nil
        last?(HeardWords(words, isCut: isCut))
    }
    func says(_ words: String) { onWords?(HeardWords(words)) }
}

/// A person who answers a question aloud. The core only shows cards here, so each test says what comes.
@MainActor struct SpokenYesTests {
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var sound: [Float] = []
        var typed: [String] = []
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) {}
        func send(_ frame: CapturedFrame) {}
        func drop(_ why: Dropping) {}
        func send(samples: [Float]) { sound += samples }
        /// Everything above the noise of the room.
        var speech: Int { sound.count { abs($0) > 0.05 } }
    }

    private let clock = ManualClock(), core = Recorder(), link = Link(), microphone = FakeMicrophone(), ear = MadeUpEar()
    private let session: Session

    init() {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: link, clock: clock,
            destination: "test", answers: ear)
        core.answers["ready"] = #"[{"effect":"bar","state":"working","text":""}]"#
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1]))
        session.setMicrophone(on: true)
        quiet(ms: 1500)
    }

    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) {
            microphone.onSamples?((0..<320).map { $0.isMultiple(of: 2) ? level : -level })
            clock.advance(by: 20)
        }
    }
    private func quiet(ms: Int) { sound(0.001, ms: ms) }
    private func speak(ms: Int) { sound(0.2, ms: ms) }

    private func show(_ id: String = "a", digest: String = "d", summary: String = "Click \\\"Send\\\"?", readFor ms: Int = 800) {
        core.answers["say"] = """
            [{"effect":"bar","state":"review","text":""},{"effect":"approval_show","approval":"\(id)","digest":"\(digest)","summary":"\(summary)","details":[]}]
            """
        link.onEvent?(.say([:]))
        quiet(ms: ms)
    }
    private func hide(_ id: String = "a") {
        core.answers["say"] = #"[{"effect":"approval_hide","approval":"\#(id)"}]"#
        link.onEvent?(.say([:]))
    }
    private var answers: [JSONValue] { core.events.filter { $0["event"]?.string == "approval" } }
    /// Says it, and is quiet until the recogniser is asked for all of it.
    private func say(_ words: String, ms: Int = 400) {
        speak(ms: ms)
        ear.says(words)
        quiet(ms: 520)
        ear.end(words)
    }

    @Test func aSpokenYesIsTheSameAsTheButton() {
        show()
        #expect(session.hearsYes)
        say("Yes, send it.")
        #expect(answers == [["event": "approval", "approval": "a", "digest": "d", "yes": true]])
        quiet(ms: 500)
        #expect(link.speech == 0, "it would be a new request, which takes a yes back")
    }

    @Test func aYesWaitsForTheEndOfTheSentence() {
        show()
        speak(ms: 400)
        ear.says("yes")
        #expect(answers.isEmpty)
        quiet(ms: 100)
        speak(ms: 500)
        ear.says("yes but change the time")
        #expect(link.speech == 900 * 16, "a correction leaves whole, as soon as it is known to be one")
        speak(ms: 100)
        quiet(ms: 1100)
        #expect(answers.isEmpty && link.speech == 1000 * 16)
    }

    @Test func aNoCountsInTheMiddleOfASentence() {
        show()
        speak(ms: 300)
        ear.says("yes no")
        #expect(answers == [["event": "approval", "approval": "a", "digest": "d", "yes": false]])
        hide()
        ear.says("yes no make")
        quiet(ms: 520)
        ear.end("yes no make it five")
        #expect(answers.count == 1 && link.speech == 300 * 16, "and what comes with it is a request")
    }

    @Test func aPlainNoGoesNowhereElse() {
        show()
        speak(ms: 300)
        ear.says("no")
        hide()
        quiet(ms: 520)
        ear.end("No.")
        quiet(ms: 500)
        #expect(answers.count == 1 && link.speech == 0)
    }

    @Test func wordsFromBeforeTheCardCouldBeReadAreNoAnswer() {
        speak(ms: 200)
        show(readFor: 0)
        speak(ms: 500)
        ear.says("yes")
        quiet(ms: 600)
        ear.end("yes")
        #expect(answers.isEmpty && link.speech == 700 * 16)
        quiet(ms: 600)
        say("yes")
        #expect(answers.count == 1, "the next one is")
    }

    @Test(arguments: [("a", "e"), ("b", "d")]) func aYesToACardThatChangedDoesNotCount(_ id: String, _ digest: String) {
        show()
        speak(ms: 300)
        show(id, digest: digest, readFor: 0)
        quiet(ms: 520)
        ear.end("yes")
        #expect(answers.isEmpty)
        quiet(ms: 500)
        say("yes")
        #expect(answers.last?["digest"]?.string == digest && answers.count == 1)
    }

    /// The person began to speak while the first one showed. By the end of the word the second one can be read and answered.
    @Test(arguments: [true, false]) func aYesNeverCountsForALaterQuestion(_ isGoneInBetween: Bool) {
        show()
        speak(ms: 300)
        if isGoneInBetween { hide() }
        show("b", digest: "e", summary: "Delete it?", readFor: 0)
        speak(ms: 500)
        #expect(session.canSayYes && session.approval?.id == "b")
        ear.says("yes")
        quiet(ms: 520)
        ear.end("yes")
        #expect(answers.isEmpty)
        quiet(ms: 500)
        say("yes")
        #expect(answers.map { $0["approval"]?.string } == ["b"])
    }

    /// The Mac plays a video. Its sound comes back through the microphone, and nothing tells it from a person in the room. What was
    /// playing when the question came is no answer. A yes that begins after that is one, which the person knows.
    @Test func theMacsOwnSoundIsHeardLikeAnyVoice() {
        speak(ms: 600)
        show(readFor: 0)
        speak(ms: 3000)
        ear.says("and then she said yes")
        quiet(ms: 600)
        ear.end("yes")
        #expect(answers.isEmpty && ear.heard == 0, "it was playing before the question")
        quiet(ms: 500)
        say("and then she said yes")
        #expect(answers.isEmpty, "a yes in the middle of other words is none")
        quiet(ms: 500)
        say("yes")
        #expect(answers.count == 1)
    }

    /// The same question about the same step, after a new look at the window.
    private func ask(_ digest: String) {
        core.answers["say"] = #"[{"effect":"check_target","id":"s1","check":1,"display":1}]"#
        core.answers["target_checked"] = """
            [{"effect":"bar","state":"review","text":""},{"effect":"approval_show","approval":"a","digest":"\(digest)","summary":"Click?",
              "card":{"sentence":"Send “Hi” to Mom?","lines":[],"about":"same"},"details":[]}]
            """
        link.onEvent?(.say([:]))
        quiet(ms: 20)
    }

    /// A chat goes on, for example. The person is reading the question, so they can answer at once.
    @Test func aQuestionThatComesBackUnchangedCanBeAnsweredAtOnce() {
        ask("d")
        quiet(ms: 800)
        ask("e")
        #expect(session.canSayYes && session.hearsYes)
        say("Yes, send it.")
        #expect(answers == [["event": "approval", "approval": "a", "digest": "e", "yes": true]] && link.speech == 0)
    }

    @Test func aYesThatWasBegunBeforeItCameBackDoesNotCount() {
        ask("d")
        quiet(ms: 800)
        speak(ms: 300)
        ask("e")
        quiet(ms: 520)
        ear.end("yes")
        #expect(answers.isEmpty && session.canSayYes, "it was for another digest")
        quiet(ms: 200)
        say("yes")
        #expect(answers.count == 1 && answers.last?["digest"]?.string == "e")
    }

    /// It was away, or the person sent a request meanwhile. It is the same one again when the word ends, and all the same too late.
    @Test(arguments: [true, false]) func aYesFromBeforeAWaitDoesNotCount(_ wasGone: Bool) {
        show()
        speak(ms: 300)
        if wasGone {
            hide()
            show(readFor: 0)
        } else {
            session.submit("not to Mom")
        }
        #expect(!session.canSayYes)
        speak(ms: 500)
        #expect(session.canSayYes && session.approval?.digest == "d")
        ear.says("yes")
        quiet(ms: 520)
        ear.end("yes")
        #expect(answers.isEmpty)
        quiet(ms: 500)
        say("yes")
        #expect(answers.count == 1)
    }

    /// It belongs to neither card. As new words it goes to the server, which also takes back whatever was agreed.
    @Test func aNoToACardThatChangedIsNoAnswerToTheNewOne() {
        show()
        speak(ms: 300)
        show("b", digest: "e")
        ear.says("no")
        quiet(ms: 520)
        ear.end("no")
        #expect(answers.isEmpty && link.speech == 300 * 16)
    }

    /// The person pressed the button and said it too.
    @Test func aYesToACardThatIsGoneIsNotANewRequest() {
        show()
        speak(ms: 300)
        hide()
        quiet(ms: 520)
        ear.end("yes")
        quiet(ms: 500)
        #expect(answers.isEmpty && link.speech == 0)
    }

    @Test func theServersWordsNeverAnswer() {
        show()
        link.onEvent?(.speech(.started, text: ""))
        link.onEvent?(.speech(.partial, text: "yes"))
        link.onEvent?(.speech(.ended, text: "yes"))
        link.onEvent?(.say(["text": "yes"]))
        #expect(answers.isEmpty)
    }

    @Test func aRecogniserThatDoesNotAnswerHoldsNothingBack() {
        show()
        speak(ms: 400)
        quiet(ms: 2000)
        #expect(answers.isEmpty && link.speech == 400 * 16)
    }

    @Test func aYesWithoutItsEndIsNoYes() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("yes", isCut: true)
        #expect(answers.isEmpty && link.speech == 400 * 16)
    }

    /// "Yes", a pause, "but not that". The answer to the first word comes only when the rest is being said, or even later.
    @Test(arguments: [false, true]) func aYesThatGoesOnAfterAPauseIsNoYes(_ comesAfterTheEnd: Bool) throws {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        let first = try #require(ear.late.first)
        speak(ms: 200)
        if !comesAfterTheEnd { first(HeardWords("yes")) }
        quiet(ms: 520)
        #expect(ear.late.count == 2)
        if comesAfterTheEnd { first(HeardWords("yes")) }
        #expect(answers.isEmpty && link.speech == 0)
        ear.end("yes", isCut: true)
        #expect(answers.isEmpty && link.speech == 600 * 16, "all of it goes on as a request")
        first(HeardWords("yes"))
        #expect(answers.isEmpty)
    }

    @Test func aLongSentenceLeavesBeforeTheConnectionGivesUp() {
        show()
        speak(ms: 1900)
        #expect(link.speech > 0)
        quiet(ms: 1000)
        #expect(link.speech == 1900 * 16)
    }

    @Test func withoutARecogniserEverythingIsAsBefore() {
        ear.isReady = false
        show()
        #expect(!session.hearsYes)
        speak(ms: 400)
        #expect(link.speech == 400 * 16 && ear.heard == 0)
    }

    @Test func stopAndMuteForgetWhatWasHeldBack() {
        show()
        speak(ms: 300)
        session.stop()
        quiet(ms: 600)
        ear.end("yes")
        #expect(answers.isEmpty && link.speech == 0)
    }

    @Test func nothingIsHeardWithoutAQuestion() {
        say("yes")
        #expect(ear.heard == 0 && answers.isEmpty && link.speech == 400 * 16)
    }

    // MARK: A paused screen

    @Test func whatIsSaidDuringAPauseIsNotSent() {
        var notices = 0
        session.onSpokeInPause = { notices += 1 }
        session.pauseScreen(true)
        quiet(ms: 1100)
        #expect(notices == 0)
        speak(ms: 400)
        #expect(notices == 1 && link.speech == 0)
        session.pauseScreen(false)
        speak(ms: 200)
        #expect(link.speech == 0, "not the end of a sentence without its beginning")
        quiet(ms: 1100)
        speak(ms: 300)
        #expect(link.speech == 300 * 16)
    }
}
