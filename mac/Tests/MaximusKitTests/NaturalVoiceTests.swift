import Foundation
import MaximusDemo
import Testing

@testable import MaximusKit

/// The end of a sentence follows its words, a stop counts from its first unfinished text, and a correction is never held back.
@MainActor struct NaturalVoiceTests {
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var sent: [(track: String, payload: JSONValue)] = []
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) { sent.append((track, payload)) }
        func send(_ frame: CapturedFrame) {}
        func drop(_ why: Dropping) {}
        func send(samples: [Float]) {}
        var words: [JSONValue] { sent.filter { $0.track == "maximus.words" }.map(\.payload) }
    }

    private let clock = ManualClock(), core = Recorder(), link = Link(), microphone = FakeMicrophone(), ear = MadeUpEar()
    private let session: Session

    init() {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: link, clock: clock,
            destination: "test", hearing: ear)
        core.answers["connection"] = #"[{"effect":"epoch","epoch":1}]"#
        clock.advance(by: 5000)
    }

    /// - Parameter state: what the bar shows when the person begins to speak. `working`: steps may be under way.
    private func connect(_ state: String = "idle") {
        core.answers["ready"] = #"[{"effect":"bar","state":"\#(state)","text":""}]"#
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1, "words": true]))
        session.listen()
        quiet(ms: 1500)
    }
    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) {
            clock.advance(by: 20)
            microphone.onSamples?((0..<320).map { $0.isMultiple(of: 2) ? level : -level })
        }
    }
    private func quiet(ms: Int) { sound(0.001, ms: ms) }
    private func speak(ms: Int) { sound(0.2, ms: ms) }
    private var stops: Int { core.events.filter { $0["event"]?.string == "stop" }.count }
    private func text(_ message: JSONValue) -> String { message["text"]?.string ?? "" }

    // MARK: The end of a sentence

    @Test func aWholeSentenceEndsBeforeHalfASecond() {
        connect()
        speak(ms: 400)
        ear.says("Open the settings.")
        speak(ms: 200)
        quiet(ms: 260)
        #expect(!ear.isAsked)
        quiet(ms: 60)
        #expect(ear.isAsked, "after \(Endpoint.closedMs) ms of quiet")
    }

    @Test func theRestOfTheQuietIsNoNewSentence() throws {
        connect()
        speak(ms: 400)
        ear.says("Open the settings.")
        speak(ms: 200)
        quiet(ms: 400)
        ear.end("Open the settings.")
        quiet(ms: 1000)
        #expect(ear.starts == 1)
        #expect(Set(link.words.map { $0["utterance"]?.string }) == ["u1"])
        #expect(try #require(link.words.last)["final"] == true)
        speak(ms: 400)
        #expect(ear.starts == 2, "whoever goes on is heard in a new sentence")
    }

    @Test(arguments: ["open the settings and", "move this to", "set the timer to twenty", "send it to Anna,", "rename my", "delete all except", "send it without"])
    func anUnfinishedSentenceWaitsForItsRest(words: String) {
        connect()
        speak(ms: 400)
        ear.says(words)
        speak(ms: 100)
        quiet(ms: 1000)
        #expect(!ear.isAsked, "people think after such a word")
        speak(ms: 300)
        ear.says(words + " the bedroom")
        quiet(ms: 480)
        #expect(!ear.isAsked)
        quiet(ms: 40)
        #expect(ear.isAsked)
    }

    @Test func evenAnUnfinishedSentenceEndsAfterALongQuiet() {
        connect()
        speak(ms: 400)
        ear.says("open the settings and")
        quiet(ms: Int(Endpoint.openMs) - 40)
        #expect(!ear.isAsked)
        quiet(ms: 60)
        #expect(ear.isAsked)
    }

    @Test func anyOtherSentenceEndsAfterHalfASecond() {
        connect()
        speak(ms: 400)
        ear.says("open the settings")
        quiet(ms: 480)
        #expect(!ear.isAsked)
        quiet(ms: 40)
        #expect(ear.isAsked)
    }

    @Test func aTextThatJustChangedIsNotYetWhole() {
        connect()
        speak(ms: 400)
        ear.says("open the")
        quiet(ms: 300)
        ear.says("Open the settings.")
        quiet(ms: 60)
        #expect(!ear.isAsked, "the recogniser is still writing")
        quiet(ms: 120)
        #expect(ear.isAsked)
    }

    // MARK: Stop

    @Test func aStopCountsAsSoonAsTheRoomIsQuiet() {
        connect("working")
        speak(ms: 400)
        ear.says("stop")
        quiet(ms: 200)
        #expect(stops == 0)
        quiet(ms: 100)
        #expect(stops == 1, "nobody is saying a next word, so there is nothing to wait for")
    }

    /// The recogniser writes the television's words into the person's sentence.
    @Test func anotherVoiceDoesNotPutTheStopOff() {
        connect("working")
        speak(ms: 400)
        ear.says([("stop", 0.2)])
        speak(ms: 300)
        ear.says([("stop", 0.2), ("and", 0.9), ("in", 1.1)])
        speak(ms: 180)
        #expect(stops == 0)
        speak(ms: 40)
        #expect(stops == 1, "from the first text that had the stop, not from the end of the sentence")
        speak(ms: 2000)
        #expect(stops == 1)
    }

    @Test func theStopIsFoundInAFirstTextThatAlreadyHasMore() {
        connect("working")
        speak(ms: 900)
        ear.says([("Stop.", 0.2), ("And", 0.9)])
        speak(ms: Int(StopWord.pauseMs) + 20)
        #expect(stops == 1)
    }

    @Test func theSentenceOfBothVoicesEndsAsAStop() {
        connect("working")
        speak(ms: 400)
        ear.says("go")
        speak(ms: 600)
        quiet(ms: 1300)
        ear.end(HeardWords("Stop. And in other news", words: [("Stop.", 0.2), ("And", 1.0), ("in", 1.2), ("other", 1.4), ("news", 1.6)].map { HeardWords.Word($0.0, begin: $0.1) }))
        #expect(stops == 1)
    }

    @Test func thePersonsOwnNextWordStillTakesItBack() throws {
        connect("working")
        speak(ms: 400)
        ear.says([("stop", 0.2)])
        speak(ms: 200)
        ear.says([("stop", 0.2), ("sharing", 0.5)])
        speak(ms: 300)
        ear.says([("stop", 0.2), ("sharing", 0.5), ("my", 0.9), ("screen", 1.1)])
        quiet(ms: 600)
        ear.end("Stop sharing my screen.")
        quiet(ms: 2000)
        #expect(stops == 0)
        #expect(text(try #require(link.words.last)) == "Stop sharing my screen.")
    }

    /// A television says the word in the middle of what it says. The sentence does not begin with it.
    @Test func aStopInsideWhatSomebodyElseSaysStopsNothing() {
        connect("working")
        speak(ms: 400)
        let said = [("the", 0.1), ("ferries", 0.3), ("had", 0.8), ("to", 1.0), ("stop", 1.2)]
        ear.says(said)
        speak(ms: 1300)
        ear.says(said + [("and", 2.5)])
        quiet(ms: 2000)
        ear.end(HeardWords("The ferries had to stop. And", words: (said + [("And", 2.5)]).map { HeardWords.Word($0.0, begin: $0.1) }))
        quiet(ms: 1000)
        #expect(stops == 0)
    }

    // MARK: Corrections

    @Test(arguments: ["no", "No,", "wait", "actually", "I mean", "sorry", "scratch that", "not that", "never mind"])
    func aCorrectionLeavesWithItsFirstWords(words: String) throws {
        connect()
        speak(ms: 400)
        ear.says(words)
        let sent = try #require(link.words.last, "nothing waits for the end of the sentence")
        #expect(text(sent) == words && sent["final"] == false)
    }

    @Test func aCorrectionAfterWordsThatWereHeldBackTakesThemAlong() {
        connect()
        speak(ms: 400)
        ear.says("scroll down")
        #expect(link.words.isEmpty, "it may be a request that needs no server")
        speak(ms: 200)
        ear.says("scroll down no wait")
        #expect(link.words.map(text) == ["scroll down no wait"])
    }

    @Test func noPhraseOfTheTableCanHoldACorrectionBack() {
        for word in SimpleRequest.takesBack {
            #expect(!SimpleRequest.mayBecome(word), "\(word)")
            #expect(!SimpleRequest.mayBecome("please \(word)"), "\(word)")
        }
        #expect(SimpleRequest.mayBecome("scroll") && SimpleRequest.mayBecome("go"))
    }
}
