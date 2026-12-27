import Foundation
import MaximusDemo
import Testing

@testable import MaximusKit

/// "Stop" is heard on this Mac, and works like the Stop button. The way to the server and back would take too long.
@MainActor struct SpokenStopTests {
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
    private func connect(_ state: String = "working") {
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
    /// How often the core was told to stop, as by the button.
    private var stops: Int { core.events.filter { $0["event"]?.string == "stop" }.count }
    private func text(_ message: JSONValue) -> String { message["text"]?.string ?? "" }

    // MARK: The words

    @Test(arguments: [
        "stop", "Stop.", "STOP!", "please stop", "Okay, stop now.", "no, stop", "No wait, stop, stop!", "stop it", "Stop that.",
        "cancel", "cancel that", "never mind", "Nevermind.", "forget it", "hey Maximus, stop", "um, stop",
    ])
    func theseEndTheWork(words: String) { #expect(SpokenStop.isOne(words)) }

    @Test(arguments: [
        "", "…", "please", "no", "wait", "don't stop", "Do not stop.", "never stop", "please don't stop now", "stop sharing",
        "stop sharing my screen", "stop the video", "stop and open the notes", "open the bus stop page", "no wait", "stop, no, go on",
        "cancel the order", "don't cancel",
    ])
    func theseDoNot(words: String) { #expect(!SpokenStop.isOne(words)) }

    // MARK: While work goes on

    @Test func aSentenceThatIsOnlyAStopStopsAtOnce() {
        connect()
        speak(ms: 400)
        ear.says("please")
        speak(ms: 300)
        quiet(ms: 520)
        #expect(ear.isAsked && stops == 0)
        ear.end("Please stop.")
        #expect(stops == 1, "without a word from the server")
        #expect(link.words.map(text) == ["please"], "the server hears of the stop, and needs no words for it")
        #expect(session.transcript.isEmpty && session.log.last == "You stopped it")
    }

    @Test func theUnfinishedWordStopsOnceNothingFollowsIt() {
        connect()
        speak(ms: 400)
        ear.says("stop")
        #expect(stops == 0, "it may go on: stop sharing my screen")
        speak(ms: 100)
        quiet(ms: Int(StopWord.pauseMs) - 120)
        #expect(stops == 0)
        quiet(ms: 60)
        #expect(stops == 1, "before the sentence is known to be over")
        #expect(!ear.isAsked, "nothing more comes of it")
        quiet(ms: 2000)
        #expect(stops == 1)
    }

    @Test func theSameWordAgainDoesNotPutItOff() {
        connect()
        speak(ms: 400)
        ear.says("stop")
        for _ in 0..<4 {
            speak(ms: 100)
            ear.says("Stop")
        }
        speak(ms: 100)
        #expect(stops == 1, "a recogniser says what it has again and again")
    }

    @Test(arguments: [["stop", "stop sharing", "stop sharing my screen"], ["don't", "don't stop"], ["stop", "stop the", "stop the video"]])
    func aLongerSentenceGoesOn(heard: [String]) throws {
        connect()
        speak(ms: 300)
        for words in heard {
            ear.says(words)
            speak(ms: 300)
        }
        quiet(ms: 520)
        let whole = try #require(heard.last)
        ear.end(whole)
        quiet(ms: 2000)
        #expect(stops == 0)
        let last = try #require(link.words.last)
        #expect(text(last) == whole && last["final"] == true, "the server gets all of it, and the work goes on")
    }

    @Test func aStopThatWasCutOffIsStillOne() {
        connect()
        speak(ms: 400)
        ear.says("go on")
        speak(ms: 200)
        quiet(ms: 520)
        ear.end(HeardWords("no stop", isCut: true))
        #expect(stops == 1, "a stop too many costs a sentence, and one too few a step")
    }

    @Test func theButtonAndTheWordStopOnce() {
        connect()
        speak(ms: 400)
        ear.says("stop")
        session.stop()
        quiet(ms: 2000)
        #expect(stops == 1)
    }

    // MARK: Without work

    @Test func withNoWorkTheWordsGoToTheServer() throws {
        connect("idle")
        speak(ms: 400)
        ear.says("stop")
        quiet(ms: 700)
        ear.end("Stop.")
        quiet(ms: 1000)
        #expect(stops == 0, "there is nothing to stop, and “cancel” may be about something on the screen")
        let last = try #require(link.words.last)
        #expect(text(last) == "Stop." && last["final"] == true)
    }
}
