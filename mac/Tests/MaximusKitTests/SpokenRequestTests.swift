import Foundation
import MaximusDemo
import Testing

@testable import MaximusKit

/// Requests that this Mac turns into words itself. The server gets text, and never a sound.
@MainActor struct SpokenRequestTests {
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var sound = 0
        /// Words, and what the core says, in the order in which it leaves.
        var sent: [(track: String, payload: JSONValue)] = []
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) { sent.append((track, payload)) }
        func send(_ frame: CapturedFrame) {}
        func drop(_ why: Dropping) {}
        func send(samples: [Float]) { sound += samples.count }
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
        core.answers["ready"] = #"[{"effect":"bar","state":"idle","text":""}]"#
        core.answers["speech"] = #"[{"effect":"send","track":"core","payload":{"v":1,"epoch":1}}]"#
        clock.advance(by: 5000)
    }

    private func connect(_ fields: [String: JSONValue] = ["words": true]) {
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(.object(fields.merging(["v": 1, "epoch": 1]) { $1 })))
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
    /// What the core was told about speech.
    private var speech: [String] {
        core.events.filter { $0["event"]?.string == "speech" }.map { ($0["state"]?.string ?? "") + ($0["cut"]?.bool == true ? " cut" : "") }
    }
    private func text(_ message: JSONValue) -> String { message["text"]?.string ?? "" }

    // MARK: A sentence

    @Test func wordsLeaveWhileThePersonSpeaks() throws {
        connect()
        speak(ms: 400)
        #expect(speech == ["started"], "before the first word, so that steps wait")
        ear.says("make this")
        speak(ms: 400)
        ear.says("make this a bar")
        #expect(link.words.map(text) == ["make this", "make this a bar"])
        #expect(link.words.allSatisfy { $0["final"] == false && $0["cut"] == nil && $0["v"] == 1 && $0["epoch"] == 1 })
        #expect(session.transcript == "make this a bar" && speech.last == "partial")
        speak(ms: 200)
        quiet(ms: 520)
        #expect(ear.isAsked && speech.last == "partial", "the end is not known yet")
        ear.end("Make this a bar chart.")
        let last = try #require(link.words.last)
        #expect(text(last) == "Make this a bar chart." && last["final"] == true && last["cut"] == nil)
        #expect(Set(link.words.map { $0["utterance"]?.string }).count == 1)
        #expect(speech.last == "ended" && link.sent.last?.track == "core", "the core hears of the end after the last words left")
        #expect(link.sent.first?.track == "core", "and of the beginning before the first")
        #expect(link.sound == 0)
    }

    @Test func theNextSentenceHasItsOwnName() {
        connect()
        for words in ["open the budget", "and the notes"] {
            speak(ms: 400)
            ear.says(words)
            quiet(ms: 520)
            ear.end(words)
            quiet(ms: 200)
        }
        let names = link.words.compactMap { $0["utterance"]?.string }
        #expect(names.count == 4 && Set(names).count == 2 && speech.filter { $0 == "ended" }.count == 2)
    }

    @Test func aShortPauseIsNoEnd() {
        connect()
        speak(ms: 400)
        quiet(ms: 400)
        speak(ms: 400)
        #expect(!ear.isAsked && speech == ["started"])
    }

    /// The person speaks softly, so the loudness says that it is over. The words say that it is not.
    @Test func newWordsKeepASentenceOpen() {
        connect()
        speak(ms: 400)
        quiet(ms: 400)
        ear.onWords?(HeardWords("delete it", words: [.init("delete", begin: 0.5), .init("it", begin: 1.3)]))
        quiet(ms: 400)
        #expect(!ear.isAsked)
        quiet(ms: 400)
        #expect(ear.isAsked)
    }

    /// It goes on before the recogniser has given the end of the first part.
    @Test func whatIsSaidMeanwhileIsTheNextSentence() {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        speak(ms: 200)
        #expect(ear.starts == 1)
        ear.end("Open the budget.")
        #expect(ear.starts == 2 && ear.heard >= 200 * 16, "nothing of it is lost")
        speak(ms: 20)
        #expect(speech == ["started", "ended", "started"])
        ear.says("not that")
        #expect(link.words.map(text) == ["Open the budget.", "not that"])
    }

    /// The end of a sentence is heard again for up to a second. A "stop" right after it must not wait for that.
    @Test func whoeverGoesOnWaitsForNoSecondHearing() {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        #expect(ear.isAsked && ear.hurries == 0)
        ear.first = "Open the budget."
        speak(ms: 60)
        #expect(ear.hurries == 1 && ear.starts == 2, "what is said now is heard at once")
        #expect(link.words.map(text) == ["Open the budget."])
        speak(ms: 100)
        ear.says("not that")
        #expect(speech == ["started", "ended", "started", "partial"] && link.words.map(text).last == "not that")
    }

    /// All of it was heard, so what follows is no rest of it.
    @Test func whatFollowsAnUnclearSentenceIsHeard() {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end(HeardWords("", isCut: true, isUnclear: true))
        #expect(link.words.last?["cut"] == true && session.problem != nil)
        speak(ms: 200)
        #expect(ear.starts == 2 && ear.heard >= 200 * 16)
        ear.says("stop that")
        #expect(link.words.map(text).last == "stop that")
    }

    // MARK: From before the first loud moment

    /// Many sentences begin softly. Here nothing of the sound leaves the Mac.
    @Test func theRecogniserGetsWhatWasBeforeTheFirstLoudMoment() {
        connect()
        speak(ms: 60)
        #expect(ear.starts == 1)
        #expect(ear.heard == SoundBefore.here + 60 * 16, "speech is noticed with the third piece")
        #expect(link.sound == 0)
    }

    /// The first request after a break makes the connection.
    @Test func soDoesTheFirstSentenceAfterABreak() {
        connect()
        link.onEvent?(.connection(up: false))
        link.onEvent?(.link(.resting))
        quiet(ms: 3000)
        speak(ms: 200)
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1, "words": true]))
        #expect(ear.starts == 1)
        #expect(ear.heard == SoundBefore.here + 200 * 16)
    }

    /// The README promises that no more than a fifth of a second goes along then.
    @Test func afterStopItIsStillAFifthOfASecond() {
        connect()
        speak(ms: 400)
        session.stop()
        link.onEvent?(.ready(["v": 1, "epoch": 2, "words": true]))
        let starts = ear.starts
        quiet(ms: 1500)
        speak(ms: 200)
        #expect(ear.starts == starts + 1 && ear.heard == SoundBefore.sent + 200 * 16)
    }

    // MARK: When each word was said

    /// "This one" is where the pointer was when the word was said, and not when it was understood.
    @Test func eachWordHasItsTimeOnTheClockOfTheMac() throws {
        connect()
        let begin = clock.nowMs
        speak(ms: 1000)
        ear.onWords?(HeardWords("click this", words: [.init("click", begin: 0.6), .init("this", begin: 1.1)]))
        let words = try #require(link.words.last?["words"]?.array)
        #expect(words.map { $0["w"]?.string } == ["click", "this"])
        let at = words.compactMap { $0["at"]?.int }
        // The recogniser also gets 600 ms from before the first loud moment.
        #expect(abs(at[0] - Int(begin)) <= 80 && at[1] - at[0] == 500, "\(at), \(begin)")
    }

    /// The app was busy, so the sound came late and all at once.
    @Test func aBusyMomentDoesNotMoveTheWords() throws {
        connect()
        let begin = clock.nowMs
        speak(ms: 200)
        clock.advance(by: 900)
        for _ in 0..<45 { microphone.onSamples?((0..<320).map { $0.isMultiple(of: 2) ? 0.2 : -0.2 }) }
        ear.onWords?(HeardWords("this", words: [.init("this", begin: 0.6)]))
        let at = try #require(link.words.last?["words"]?.array?.first?["at"]?.int)
        #expect(abs(at - Int(begin)) <= 80, "\(at), \(begin)")
    }

    /// The client sends no message above 16 KB, not even the last one, and then the sentence would never end for the server.
    @Test(arguments: [(60, true), (600, false)]) func aLongSentenceGoesWithoutTimesAndNotAtAll(count: Int, hasTimes: Bool) throws {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        let words = (0..<count).map { HeardWords.Word("word\($0)", begin: Double($0) / 10) }
        let whole = words.map(\.text).joined(separator: " ")
        ear.end(HeardWords(whole, words: words))
        let last = try #require(link.words.last)
        #expect(text(last) == whole && last["final"] == true && last["cut"] == nil && last.text.utf8.count < 13_000)
        #expect((last["words"]?.array?.count == count) == hasTimes && (last["words"] == nil) != hasTimes)
    }

    // MARK: Noise

    /// Nobody said anything, so there is nothing to say again.
    @Test func aKnockWhileTheRecogniserIsAwayIsNothing() {
        ear.isReady = false
        connect()
        speak(ms: 80)
        quiet(ms: 12_000)
        #expect(session.problem == nil && speech.isEmpty && link.words.isEmpty)
        ear.isReady = true
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("open the budget")
        #expect(link.words.map(text) == ["open the budget"])
    }

    @Test func aKnockIsNoRequest() {
        connect()
        speak(ms: 80)
        quiet(ms: 600)
        ear.end("")
        quiet(ms: 500)
        #expect(speech.isEmpty && link.words.isEmpty)
    }

    @Test func aNoiseThatWasTakenForSpeechEndsWithoutWords() {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("")
        #expect(speech == ["started", "ended"] && link.words.map(text) == [""] && link.words.last?["final"] == true)
    }

    /// A recogniser may write a mark for a noise. The server would take that for something that was said, and ask what it was.
    @Test(arguments: [".", " … ", "?!", "—"]) func aTextWithoutAnyWordIsNone(mark: String) {
        connect()
        speak(ms: 400)
        ear.says(mark)
        #expect(link.words.isEmpty && session.transcript.isEmpty && speech == ["started"])
        quiet(ms: 520)
        ear.end(mark)
        #expect(speech == ["started", "ended"] && link.words.map(text) == [""] && link.words.last?["final"] == true)
        #expect(link.words.last?["cut"] == nil && session.problem == nil)
    }

    /// Nobody was told of it, so nobody is told of its end.
    @Test func aShortNoiseWithAMarkGoesNowhere() {
        connect()
        speak(ms: 80)
        ear.says(".")
        quiet(ms: 600)
        ear.end(".")
        #expect(speech.isEmpty && link.words.isEmpty)
    }

    @Test(arguments: ["5", "नहीं", "是"]) func aWordNeedsNoLatinLetter(word: String) {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end(word)
        #expect(link.words.map(text) == [word])
    }

    /// "No" can be shorter than a noise has to be.
    @Test func aShortWordCounts() {
        connect()
        speak(ms: 80)
        ear.says("no")
        quiet(ms: 520)
        ear.end("No.")
        #expect(speech == ["started", "partial", "ended"] && link.words.map(text) == ["no", "No."])
    }

    // MARK: Broken off

    @Test func aSentenceThatIsBrokenOffSaysSo() throws {
        connect()
        speak(ms: 400)
        ear.says("delete the")
        session.setMicrophone(on: false)
        let last = try #require(link.words.last)
        #expect(text(last) == "delete the" && last["final"] == true && last["cut"] == true && speech.last == "ended cut")
        ear.end("delete the files")
        #expect(link.words.count == 2, "nothing comes after it")
    }

    /// Only what had left before the field got the focus. A word from after that may be a part of the password.
    @Test func aPasswordFieldEndsItWithTheWordsFromBefore() throws {
        connect()
        speak(ms: 400)
        ear.says("log me in with")
        session.passwordField(focused: true)
        ear.says("log me in with secret")
        #expect(link.words.map(text) == ["log me in with", "log me in with"] && link.words.last?["cut"] == true)
        #expect(!session.transcript.contains("secret"))
    }

    @Test func nothingLeavesAfterStop() {
        connect()
        speak(ms: 400)
        ear.says("delete the")
        let before = link.words.count
        session.stop()
        ear.says("delete the files")
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("delete the files now")
        #expect(link.words.count == before)
        quiet(ms: 600)
        speak(ms: 300)
        ear.says("open the notes")
        #expect(link.words.last.map(text) == "open the notes", "a new sentence after a second of quiet does")
    }

    @Test(arguments: [true, false]) func aLostConnectionEndsIt(_ comesBack: Bool) {
        connect()
        speak(ms: 400)
        ear.says("delete the")
        link.onEvent?(.connection(up: false))
        #expect(speech.last == "ended cut")
        if comesBack { connect() }
        let before = link.words.count
        ear.end("delete the files")
        #expect(link.words.count == before)
    }

    @Test func aRecogniserThatEndsInTheMiddleBreaksItOff() {
        connect()
        speak(ms: 400)
        ear.says("delete the")
        ear.isReady = false
        speak(ms: 40)
        #expect(link.words.last?["cut"] == true && speech.last == "ended cut")
        ear.isReady = true
        speak(ms: 600)
        #expect(speech.filter { $0 == "started" }.count == 1, "the rest of it is no sentence")
        quiet(ms: 1200)
        speak(ms: 400)
        #expect(speech.last == "started")
    }

    @Test func aRecogniserThatNeverAnswersBreaksItOff() {
        connect()
        speak(ms: 400)
        ear.says("delete the")
        // After "the" the sentence goes on, so its end is asked for later.
        quiet(ms: Int(Endpoint.openMs) + 3100)
        #expect(link.words.last?["cut"] == true && link.words.last.map(text) == "delete the" && speech.last == "ended cut")
    }

    /// "Delete the files", a pause, "except the budget". The second part must not go out alone.
    @Test func whatFollowsABrokenSentenceIsNotSentAlone() {
        connect()
        speak(ms: 400)
        ear.says("delete the files")
        quiet(ms: 600)
        speak(ms: 400)
        quiet(ms: 3000)
        #expect(link.words.last?["cut"] == true)
        ear.says("except the budget")
        quiet(ms: 600)
        ear.end("except the budget")
        #expect(link.words.last.map(text) == "delete the files" && session.problem?.contains("say it again") == true)
    }

    /// A video that never pauses. Sound is heard for no more than a minute as one sentence either.
    @Test func oneSentenceIsNeverLongerThanAMinute() {
        connect()
        func talk(times: Int) {
            for _ in 0..<times {
                speak(ms: 400)
                quiet(ms: 200)
            }
        }
        talk(times: 98)
        #expect(!ear.isAsked)
        talk(times: 2)
        #expect(ear.isAsked)
        ear.end("and so on")
        speak(ms: 20)
        #expect(speech == ["started", "ended", "started"])
    }

    @Test func aCutFromTheRecogniserIsPassedOn() {
        connect()
        speak(ms: 400)
        quiet(ms: 520)
        ear.end("delete the", isCut: true)
        #expect(link.words.last?["cut"] == true && speech.last == "ended cut")
    }

    /// The server takes 8000 characters. A video that talks without a pause gets there.
    @Test func whatIsTooLongIsBrokenOff() {
        connect()
        speak(ms: 400)
        ear.says(String(repeating: "word ", count: 1300))
        #expect(link.words.last?["cut"] == true && speech.last == "ended cut")
        #expect(link.words.allSatisfy { text($0).count < 8000 })
    }

    // MARK: Before anybody can hear it

    /// The first word makes the connection. All of the sentence is kept meanwhile, because nothing leaves this Mac for it.
    @Test func theFirstSentenceWaitsForTheConnection() {
        session.listen()
        link.onEvent?(.link(.resting))
        quiet(ms: 1500)
        speak(ms: 3000)
        #expect(ear.starts == 0 && link.sent.isEmpty)
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        speak(ms: 100)
        #expect(link.words.isEmpty && ear.starts == 0, "the server has not said yet that it takes words")
        link.onEvent?(.ready(["v": 1, "epoch": 1, "words": true]))
        #expect(ear.starts == 1 && ear.heard >= 3100 * 16)
        ear.says("open the budget")
        #expect(link.words.map(text) == ["open the budget"] && link.sound == 0)
    }

    /// The person was done before there was a connection.
    @Test func aWholeSentenceFromBeforeTheConnectionIsHeard() {
        session.listen()
        link.onEvent?(.link(.resting))
        quiet(ms: 1500)
        speak(ms: 800)
        quiet(ms: 900)
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1, "words": true]))
        quiet(ms: 40)
        #expect(ear.isAsked)
        ear.end("open the budget")
        #expect(link.words.map(text) == ["open the budget"] && speech == ["started", "ended"])
    }

    /// It takes a moment to start, the very first time up to 16 seconds.
    @Test func soundWaitsForTheRecogniser() {
        ear.isReady = false
        connect()
        speak(ms: 1000)
        quiet(ms: 700)
        #expect(ear.heard == 0 && speech == ["started"])
        ear.isReady = true
        quiet(ms: 20)
        #expect(ear.starts == 1 && ear.heard >= 1700 * 16 && ear.isAsked)
        ear.end("open the budget")
        #expect(link.words.map(text) == ["open the budget"])
    }

    @Test func soundDoesNotWaitForEver() {
        ear.isReady = false
        connect()
        speak(ms: 21_000)
        #expect(speech == ["started", "ended cut"] && link.words.first?["cut"] == true)
        #expect(session.problem?.contains("say it again") == true)
    }

    /// The files that it needs turned out to be changed. The server must not wait for the end, and gets no sound instead.
    @Test func withoutARecogniserTheSentenceEndsAndNothingFollows() {
        connect(["words": true, "voice": true])
        speak(ms: 400)
        ear.says("do not")
        session.hearNobody()
        #expect(link.words.last.map(text) == "do not" && link.words.last?["cut"] == true && speech.last == "ended cut")
        #expect(session.microphone == .off && !session.canHear && session.problem == HeardHere.notNow.cannotHear)
        let count = link.words.count
        for up in [false, true] { link.onEvent?(.connection(up: up)) }
        link.onEvent?(.ready(["v": 1, "epoch": 1, "words": true, "voice": true]))
        session.setMicrophone(on: true)
        speak(ms: 800)
        #expect(session.microphone == .off && link.words.count == count && link.sound == 0)
    }

    // MARK: Servers

    @Test func aServerThatDoesNotTakeWordsGetsNeitherWordsNorSound() {
        connect(["voice": true])
        session.setMicrophone(on: true)
        speak(ms: 800)
        #expect(session.microphone == .off && !session.canHear && link.words.isEmpty && link.sound == 0 && speech.isEmpty)
        #expect(session.problem?.contains("please type") == true)
    }

    @Test func aServerThatCannotHearTakesWords() {
        connect(["voice": false, "words": true])
        #expect(session.microphone == .on && session.canHear && session.problem == nil)
    }

    /// It recognises something else in its own sound, such as nothing at all.
    @Test func theServersOwnWordsDoNotCount() {
        connect()
        link.onEvent?(.speech(.started, text: ""))
        link.onEvent?(.speech(.partial, text: "delete it", sentence: 1))
        link.onEvent?(.sentenceOver(1, isCut: true))
        #expect(speech.isEmpty && session.transcript.isEmpty)
    }

    @Test func theCoreDoesNotGetTheNewField() {
        connect()
        #expect(core.events.last { $0["event"]?.string == "ready" }?["words"] == nil)
    }
}
