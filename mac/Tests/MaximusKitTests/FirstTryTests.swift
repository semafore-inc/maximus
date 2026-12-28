import Foundation
import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// What confused somebody at their first try: where the screen goes, what became of a request, and a microphone for nobody.
@MainActor struct FirstTryTests {
    private let clock = ManualClock()
    private let server = HostileServer()

    private func session(at place: String = Destination.thisMac.name, view: String = "live") -> Session {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: RustCore(settings: ["view": .string(view)]), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer,
            input: computer, link: server, clock: clock, destination: place)
        server.onEvent?(.link(.connected))
        session.connect()
        return session
    }
    private func ready(_ more: [String: JSONValue] = [:]) {
        server.onEvent?(.ready(.object(["v": 1, "epoch": 1, "resumed": true, "live": true].merging(more) { $1 })))
    }
    private func fail(ask: Int = 1, epoch: Int = 1, saying words: String = "It did not work. Please have a look.") {
        server.task(epoch: epoch, ask: ask)
        server.onEvent?(.say(["v": 1, "epoch": .number(Double(epoch)), "task": "t", "text": .string(words)]))
        server.task(epoch: epoch, ask: ask, state: "failed")
    }

    // MARK: Where the screen goes

    @Test func aServerOnThisMacIsNotAPlaceThatTheScreenIsSentTo() {
        let session = session()
        ready()
        #expect(session.looking == .sending("Maximus sees your screen all the time. Its server runs on this Mac"))
        ready(["hosted": false])
        #expect(session.looking == .sending("Maximus sees your screen all the time. The pictures stay on this Mac"))
        ready(["hosted": "models.example.com"])
        #expect(session.looking == .sending("Maximus sees your screen all the time. Pictures go from this Mac to models.example.com"))
    }

    @Test func forOneRequestItSaysSo() {
        let session = session(view: "request")
        ready(["hosted": "models.example.com"])
        session.submit("Please start")
        #expect(session.looking == .sending("Maximus sees your screen for this request. Pictures go from this Mac to models.example.com"))
    }

    @Test func anotherServerIsNamedAndSoIsWhatComesAfterIt() {
        let session = session(at: "maximus.example.com")
        ready(["hosted": false])
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com all the time"))
        ready(["hosted": "models.example.com"])
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com all the time. From there, pictures go to models.example.com"))
    }

    /// Whatever cannot be read as a name must not hide that pictures go further.
    @Test(arguments: [true, "", " \n", "\u{202E}\u{7}", 7, ["a": 1]] as [JSONValue]) func aServiceWithoutAUsableNameIsStillTold(_ value: JSONValue) {
        let session = session()
        ready(["hosted": value])
        #expect(session.looking.words.hasSuffix("Pictures go from this Mac to a hosted service"))
    }

    @Test func aNameCannotWriteItsOwnSentences() {
        let session = session()
        ready(["hosted": .string("a\nb\u{202E}c" + String(repeating: "x", count: 500))])
        let words = session.looking.words
        #expect(words.contains("to abcx") && words.unicodeScalars.count < 200 && !words.contains("\n") && !words.contains("\u{202E}"))
    }

    @Test func itCountsForOneConnection() {
        let session = session()
        ready(["hosted": false])
        server.onEvent?(.connection(up: false))
        session.connect()
        ready()
        #expect(session.looking.words.hasSuffix("Its server runs on this Mac"))
    }

    // MARK: What became of a request

    @Test func aFailedRequestIsNamedAndTheBarIsNotReady() {
        let session = session()
        ready()
        session.submit("Open the garden page")
        #expect(session.unfinished == nil)
        fail()
        #expect(session.unfinished == "Open the garden page" && session.reply == "It did not work. Please have a look.")
        #expect(session.words.state == "Not finished" && session.words.headline == "It did not work. Please have a look.")
        #expect(session.words.buttons == [.talk, .settings])
    }

    @Test func aRequestGivenUpWithoutAWordStillSaysSomething() {
        let session = session()
        ready()
        session.submit("Open the garden page")
        server.task()
        server.task(state: "failed")
        #expect(session.unfinished == "Open the garden page" && session.reply.isEmpty)
        #expect(session.words.state == "Not finished" && session.words.headline == NotFinished.noWord)
    }

    /// The core says how each step ended, so the bar can say what was done, also if the server gives up without a word.
    @Test func withoutAWordTheBarSaysWhatTheStepsCameTo() {
        let session = session()
        ready()
        session.submit("Mark the title")
        server.task(rev: 2)
        server.act("a1", ["kind": "note", "text": "Here"], rev: 2)
        server.act("a2", ["kind": "click", "x": 500, "y": 500, "target": ["label": "Title", "role": "button"]], rev: 1)
        #expect(server.statuses("a1") == ["done"] && server.statuses("a2") == ["stale"])
        server.task(rev: 2, state: "failed")
        #expect(session.trail.sentence == "I left a note, but could not click “Title”, because the request had changed meanwhile")
        #expect(session.words.state == "Not finished" && session.words.headline == "Not finished. What happened is below")
        // The next request starts with nothing done.
        session.submit("Something else")
        #expect(session.trail == Trail())
    }

    /// What was said after the first words belongs to the same request, and so do its steps.
    @Test func moreWordsForTheSameRequestKeepItsSteps() {
        let session = session()
        ready()
        session.submit("Mark the title")
        server.task()
        server.act("a1", ["kind": "note", "text": "Here"])
        session.submit("and make it blue")
        #expect(session.trail.done.count == 1)
    }

    /// The icon in the bar has no room for a sentence, and still has to say where the pictures end up.
    @Test func thePlaceNextToTheEyeNamesWhereverPicturesGo() {
        let session = session(at: "maximus.example.com")
        ready()
        #expect(session.screenPlace == "maximus.example.com")
        ready(["hosted": "models.example.com"])
        #expect(session.screenPlace == "maximus.example.com + 1 more", "two long names would both be cut")
        #expect(session.looking.words.hasSuffix("From there, pictures go to models.example.com"), "the whole sentence is one press away")
        ready(["hosted": "ai.test"])
        #expect(session.screenPlace == "maximus.example.com → ai.test")
        ready(["hosted": false])
        #expect(session.screenPlace == "maximus.example.com")
    }

    @Test func itGoesAwayWithTheNextRequestAStopOrThePerson() {
        let session = session()
        ready()
        session.submit("One")
        fail()
        session.submit("Two")
        #expect(session.unfinished == nil && session.words.state != "Not finished")
        fail(ask: 2)
        #expect(session.unfinished == "Two")
        session.clearUnfinished()
        #expect(session.unfinished == nil && session.reply.isEmpty && session.words.state == "Ready")
        session.submit("Three")
        fail(ask: 3)
        #expect(session.unfinished == "Three")
        session.stop()
        #expect(session.unfinished == nil)
    }

    @Test func onlyTheNewestRequestCanFail() {
        let session = session()
        ready()
        session.submit("One")
        server.task()
        session.submit("Two")
        server.task(state: "failed")
        #expect(session.unfinished == nil)
        fail(ask: 2, epoch: 9)
        #expect(session.unfinished == nil, "from another time")
        server.task(ask: 2, state: "done")
        server.task(ask: 2, state: "failed")
        #expect(session.unfinished == nil, "it was done")
    }

    @Test func whatIsAddedWhileItWorksBelongsToTheSameRequest() {
        let session = session()
        ready()
        session.submit("Open the garden page")
        server.task()
        session.submit("No, the one about roses")
        fail(ask: 2)
        #expect(session.unfinished == "Open the garden page. No, the one about roses")
    }

    @Test func aSpokenRequestIsNamedToo() {
        let session = session()
        ready()
        session.setMicrophone(on: true)
        server.onEvent?(.speech(.started, text: "open"))
        server.onEvent?(.speech(.partial, text: "open the garden page"))
        server.onEvent?(.speech(.ended, text: "open the garden page"))
        fail()
        #expect(session.unfinished == "open the garden page")
        #expect(session.words.state == "Listening", "the microphone is on, and that matters more")
        server.onEvent?(.speech(.started, text: "again"))
        #expect(session.unfinished == nil)
    }

    /// Somebody in the room said something while Maximus worked.
    @Test func wordsThatWereNotForMaximusAreNoPartOfTheRequest() {
        let session = session()
        ready()
        session.setMicrophone(on: true)
        session.submit("Open the garden page")
        server.task()
        server.onEvent?(.speech(.started, text: "dinner is ready"))
        server.onEvent?(.speech(.ended, text: "dinner is ready"))
        server.task(ask: 2, state: "ignored")
        fail(ask: 1)
        #expect(session.unfinished == "Open the garden page")
    }

    // MARK: A microphone for nobody

    @Test func aServerWithoutSpeechOffersNoVoice() {
        let session = session()
        #expect(session.canHear)
        ready(["voice": false])
        #expect(!session.canHear && session.voiceWords == "Mic off" && session.problem == nil, "nobody turned it on")
        // It is most likely the same server that comes back.
        server.onEvent?(.connection(up: false))
        #expect(!session.canHear)
        session.connect()
        ready(["voice": true])
        #expect(session.canHear && session.voiceWords == "Mic off")
    }

    // MARK: The bar and the control

    @Test func theBarHearsOfThePlaceBeforeTheControlIsRead() {
        let session = session(view: "request")
        var told: [[ScreenPoint]] = []
        session.onAim = { points, _ in
            told.append(points)
            return false
        }
        ready()
        session.submit("Please start")
        server.task()
        server.click("a", on: "Bar")
        #expect(told.count == 1 && told.last?.count == 1 && server.statuses("a").isEmpty)
        clock.advance(by: 2000)
        #expect(server.statuses("a") == ["done"] && told.last?.count == 1, "it stays away while the work goes on")
        server.task(state: "done")
        #expect(told.last == [])
    }
}
