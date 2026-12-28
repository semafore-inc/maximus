import Foundation
import MaximusDemo
import Testing

@testable import MaximusKit

/// A person who answers a question aloud. The core only shows cards here, so each test says what comes.
@MainActor struct SpokenYesTests {
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var sound = 0
        /// The newest text of each sentence that went out as a request.
        var requests: [String] { said.map(\.text) }
        private var said: [(name: String?, text: String)] = []
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) {
            guard track == "maximus.words" else { return }
            let name = payload["utterance"]?.string
            said = said.filter { $0.name != name } + [(name, payload["text"]?.string ?? "")]
        }
        func send(_ frame: CapturedFrame) {}
        func drop(_ why: Dropping) {}
        func send(samples: [Float]) { sound += samples.count }
    }

    private let clock = ManualClock(), core = Recorder(), link = Link(), microphone = FakeMicrophone(), ear = MadeUpEar(), speakers = MadeUpSpeakers()
    private let session: Session

    init() {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: link, clock: clock,
            destination: "test", hearing: ear, sound: speakers)
        core.answers["ready"] = #"[{"effect":"bar","state":"working","text":""}]"#
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1, "words": true]))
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
        #expect(link.requests.isEmpty && link.sound == 0, "it would be a new request, which takes a yes back")
    }

    @Test func aYesWaitsForTheEndOfTheSentence() {
        show()
        speak(ms: 400)
        ear.says("yes")
        #expect(answers.isEmpty)
        quiet(ms: 100)
        speak(ms: 500)
        ear.says("yes but change the time")
        #expect(link.requests == ["yes but change the time"], "a correction leaves whole, as soon as it is known to be one")
        speak(ms: 100)
        quiet(ms: 520)
        ear.end("Yes, but change the time to five.")
        #expect(answers.isEmpty && link.requests == ["Yes, but change the time to five."])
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
        #expect(answers.count == 1 && link.requests == ["yes no make it five"], "and what comes with it is a request")
    }

    @Test func aPlainNoGoesNowhereElse() {
        show()
        speak(ms: 300)
        ear.says("no")
        hide()
        quiet(ms: 520)
        ear.end("No.")
        quiet(ms: 500)
        #expect(answers.count == 1 && link.requests.isEmpty)
    }

    @Test func wordsFromBeforeTheCardCouldBeReadAreNoAnswer() {
        speak(ms: 200)
        show(readFor: 0)
        speak(ms: 500)
        ear.says("yes")
        quiet(ms: 600)
        ear.end("yes")
        #expect(answers.isEmpty && link.requests == ["yes"])
        quiet(ms: 600)
        say("yes")
        #expect(answers.count == 1, "the next one is")
    }

    /// It was too soft to begin a sentence. With a loud noise right after the card, it must not come along.
    @Test func soundFromBeforeTheCardCouldBeReadIsNoPartOfTheAnswer() {
        show(readFor: 420)
        speak(ms: 100)
        #expect(ear.starts == 1 && ear.heard <= (40 + 100) * 16, "an answer counts from 400 ms on")
    }

    /// The same while the app waits for quiet, as after a sentence that broke off.
    @Test func norIfItCameWhileNobodyListened() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("", isCut: true)
        quiet(ms: 1200)
        let starts = ear.starts
        show("b", digest: "e", readFor: 420)
        speak(ms: 100)
        #expect(ear.starts == starts + 1 && ear.heard <= (40 + 100) * 16)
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
        #expect(answers == [["event": "approval", "approval": "a", "digest": "e", "yes": true]] && link.requests.isEmpty)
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
        #expect(answers.isEmpty && link.requests == ["no"])
    }

    /// The person pressed the button and said it too.
    @Test func aYesToACardThatIsGoneIsNotANewRequest() {
        show()
        speak(ms: 300)
        hide()
        quiet(ms: 520)
        ear.end("yes")
        quiet(ms: 500)
        #expect(answers.isEmpty && link.requests.isEmpty)
    }

    @Test func theServersWordsNeverAnswer() {
        show()
        link.onEvent?(.speech(.started, text: ""))
        link.onEvent?(.speech(.partial, text: "yes"))
        link.onEvent?(.speech(.ended, text: "yes"))
        link.onEvent?(.say(["text": "yes"]))
        #expect(answers.isEmpty)
    }

    /// The server asks for the rest then.
    @Test func aRecogniserThatDoesNotAnswerHoldsNothingBack() {
        show()
        speak(ms: 400)
        ear.says("yes")
        quiet(ms: 3600)
        #expect(answers.isEmpty && link.requests == ["yes"])
    }

    /// "Don't you dare say yes": the recogniser ends in the middle and comes back for the last word.
    @Test func theEndOfASentenceThatWasLostIsNoAnswer() {
        show()
        speak(ms: 400)
        ear.isReady = false
        speak(ms: 100)
        ear.isReady = true
        speak(ms: 400)
        ear.says("yes")
        quiet(ms: 520)
        ear.end("yes")
        #expect(answers.isEmpty && link.requests.isEmpty && session.problem?.contains("say it again") == true)
        quiet(ms: 1000)
        say("yes")
        #expect(answers.count == 1, "the whole one counts")
    }

    @Test func aNoiseDuringAQuestionGoesNowhere() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("")
        #expect(answers.isEmpty && link.requests.isEmpty && !core.events.contains { $0["event"]?.string == "speech" })
    }

    @Test func aYesWithoutItsEndIsNoYes() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("yes", isCut: true)
        #expect(answers.isEmpty && link.requests == ["yes"])
    }

    /// This Mac hears a finished sentence twice, and the second text counts. But it must not agree to a step by itself.
    @Test(arguments: ["yet", "yes but not that one", "guess", "send it"]) func aYesThatOnlyTheSecondHearingHasIsNoYes(first: String) {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end(HeardWords("Yes.", first: first))
        #expect(answers.isEmpty && link.requests == [first], "what was heard first counts, as if there were no second time")
    }

    @Test func aYesThatOnlyTheFirstHearingHasIsNoYes() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end(HeardWords("Yes, but later.", first: "yes"))
        #expect(answers.isEmpty && link.requests == ["Yes, but later."])
    }

    @Test func aYesOfBothHearingsCounts() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end(HeardWords("Yeah, send it.", first: "yes send it"))
        #expect(answers.map { $0["yes"] } == [true] && link.requests.isEmpty)
    }

    /// One of the two had a refusal that the other had not, so there is no text that counts.
    @Test func ifTheTwoTextsDisagreeAboutANoThePersonIsAskedToSayItAgain() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("", isCut: true)
        #expect(answers.isEmpty && link.requests.isEmpty)
        #expect(session.problem?.contains("Please say it again") == true)
        quiet(ms: 1000)
        say("yes")
        #expect(answers.map { $0["yes"] } == [true], "the question is still there")
    }

    /// "Yes", a pause, "but not that". The answer to the first word comes only when the rest is being said.
    @Test func aYesThatGoesOnAfterAPauseIsNoYes() {
        show()
        speak(ms: 400)
        quiet(ms: 520)
        speak(ms: 200)
        ear.end("Yes.")
        #expect(answers.isEmpty && link.requests == ["Yes."], "it goes on as a request")
        ear.says("but not that")
        quiet(ms: 520)
        ear.end("But not that.")
        #expect(answers.isEmpty && link.requests == ["Yes.", "But not that."])
        ear.late.first?(HeardWords("yes"))
        #expect(answers.isEmpty)
    }

    /// The question changes while the recogniser still works on the end of a sentence, and the person has begun the next one.
    @Test func wordsThatBeganBeforeAQuestionAreNoAnswerToIt() {
        speak(ms: 400)
        quiet(ms: 520)
        speak(ms: 200)
        show(readFor: 0)
        speak(ms: 500)
        ear.end("Open the budget.")
        ear.says("yes")
        quiet(ms: 520)
        ear.end("yes")
        #expect(answers.isEmpty && link.requests == ["Open the budget.", "yes"])
    }

    /// Only the person decides how long a yes takes.
    @Test func aSlowYesCounts() {
        show()
        speak(ms: 1500)
        quiet(ms: 900)
        ear.end("Yes, please.")
        #expect(answers.map { $0["yes"]?.bool } == [true] && link.requests.isEmpty)
    }

    /// The person has pressed Yes meanwhile, and the step may be about to begin.
    @Test func aNoToAStepThatHasJustBegunLeavesAtOnce() {
        show()
        speak(ms: 300)
        hide()
        ear.says("no wait")
        #expect(link.requests == ["no wait"] && answers.isEmpty)
    }

    @Test func aRecogniserThatIsNotReadyPromisesNothing() {
        ear.isReady = false
        show()
        #expect(!session.hearsYes)
    }

    /// Whatever the server hears could be made up by it, so without a recogniser of our own there is no yes by voice.
    @Test func withoutARecogniserTheServerIsNoWayToAnswer() {
        let link = Link(), core = Recorder(), microphone = FakeMicrophone()
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: link, clock: clock,
            destination: "test")
        core.answers["ready"] = #"[{"effect":"bar","state":"review","text":""},{"effect":"approval_show","approval":"a","digest":"d","summary":"Click?","details":[]}]"#
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1]))
        session.setMicrophone(on: true)
        clock.advance(by: 800)
        #expect(session.canSayYes && !session.hearsYes)
        microphone.onSamples?((0..<3200).map { $0.isMultiple(of: 2) ? 0.2 : -0.2 })
        #expect(link.sound == 3200, "it leaves as sound, as ever")
        link.onEvent?(.speech(.started, text: ""))
        link.onEvent?(.speech(.partial, text: "yes"))
        link.onEvent?(.speech(.ended, text: "yes"))
        #expect(!core.events.contains { $0["event"]?.string == "approval" })
    }

    @Test func stopAndMuteForgetWhatWasHeldBack() {
        show()
        speak(ms: 300)
        session.stop()
        quiet(ms: 600)
        ear.end("yes")
        #expect(answers.isEmpty && link.requests.isEmpty)
    }

    @Test func withoutAQuestionYesIsARequest() {
        say("yes")
        #expect(answers.isEmpty && link.requests == ["yes"])
    }

    // MARK: A paused screen

    @Test func whatIsSaidDuringAPauseIsNotSent() {
        var notices = 0
        session.onSpokeInPause = { notices += 1 }
        session.pauseScreen(true)
        quiet(ms: 1100)
        #expect(notices == 0)
        speak(ms: 400)
        #expect(notices == 1 && link.requests.isEmpty)
        session.pauseScreen(false)
        speak(ms: 200)
        ear.says("the end")
        #expect(link.requests.isEmpty, "not the end of a sentence without its beginning")
        quiet(ms: 1100)
        speak(ms: 300)
        ear.says("open it")
        #expect(link.requests == ["open it"])
    }
}
