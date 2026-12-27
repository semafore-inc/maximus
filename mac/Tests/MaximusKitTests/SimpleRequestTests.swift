import Foundation
import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// Which words are a simple request, and which are not.
struct SimpleRequestWordsTests {
    static let scrolls: [(String, Double)] = [
        ("scroll down", 500), ("scroll down a little", 200), ("scroll down a bit", 200), ("scroll down a page", 850),
        ("scroll down one page", 850), ("page down", 850), ("scroll up", -500), ("scroll up a little", -200),
        ("scroll up a bit", -200), ("scroll up a page", -850), ("scroll up one page", -850), ("page up", -850),
    ]
    static let keys: [(String, [String])] = [
        ("scroll to the top", ["home"]), ("scroll to the bottom", ["end"]), ("go back", ["cmd", "["]), ("go forward", ["cmd", "]"]),
    ]

    @Test(arguments: scrolls) func scrolling(words: String, dy: Double) {
        #expect(SimpleRequest(words)?.step == .scroll(dy: dy))
    }

    @Test(arguments: keys) func aKey(words: String, keys: [String]) {
        guard case .key(let pressed, _) = SimpleRequest(words)?.step else { return #expect(Bool(false), "\(words) is no key") }
        #expect(pressed == keys)
    }

    @Test(arguments: ["stop", "cancel", "Stop.", " STOP! "]) func stopping(words: String) {
        #expect(SimpleRequest(words)?.step == .stop)
    }

    @Test(arguments: ["clear", "clear that", "clear the drawings", "Clear the drawings."]) func clearing(words: String) {
        #expect(SimpleRequest(words)?.step == .clearDrawings)
    }

    /// Every phrase in the table has a test above. Whoever adds one adds it there too.
    @Test func everyPhraseIsTested() {
        let tested = Self.scrolls.map(\.0) + Self.keys.map(\.0) + ["stop", "cancel", "clear", "clear that", "clear the drawings"]
        #expect(Set(SimpleRequest.phrases.keys) == Set(tested))
    }

    @Test(arguments: ["Scroll down.", "  scroll   DOWN  ", "Scroll down, please.", "please scroll down", "Scroll down!"])
    func howItIsWrittenDoesNotMatter(words: String) {
        #expect(SimpleRequest(words)?.step == .scroll(dy: 500))
    }

    @Test(arguments: [
        "scroll down and click Save", "scroll down to the comments", "scroll", "down", "scroll down twice", "don't scroll down",
        "do not go back", "scroll down a little more", "go back to the report", "scroll down scroll down",
        "can you scroll down", "scroll down in Safari", "go back and delete it", "", "   ", "please", "scroll-down", "scroll down, stop",
        "stop it", "clear the text", "scrolldown", "scroll down please please",
    ])
    func nearMissesGoToTheServer(words: String) {
        #expect(SimpleRequest(words) == nil)
    }

    @Test func halfASentenceMayStillBecomeOne() {
        for words in ["scroll", "Scroll down", "scroll down a", "go", "please scroll", "scroll to the"] {
            #expect(SimpleRequest.mayBecome(words), "\(words)")
        }
        for words in ["scroll down and", "open", "scrolling", "go back to", "", "scroll down a little more"] {
            #expect(!SimpleRequest.mayBecome(words), "\(words)")
        }
    }

    @Test func scrollingNeedsNoApp() {
        let action = SimpleRequest("scroll down a little")?.action(front: nil)
        #expect(action == ["kind": "scroll", "dy": 200])
    }

    /// In a text editor the same key moves the text. Only where it is the standard key for it.
    @Test func goingBackNeedsAnAppThatHasIt() {
        let back = SimpleRequest("go back")
        #expect(back?.action(front: "com.apple.Safari") == ["kind": "key", "keys": ["cmd", "["]])
        #expect(back?.action(front: "com.apple.finder") != nil)
        #expect(back?.action(front: "com.apple.dt.Xcode") == nil)
        #expect(back?.action(front: nil) == nil)
        #expect(SimpleRequest("scroll to the top")?.action(front: nil) == ["kind": "key", "keys": ["home"]])
    }

    @Test func whatIsDoneWithoutTheCoreHasNoStep() {
        #expect(SimpleRequest("stop")?.action(front: "com.apple.Safari") == nil)
        #expect(SimpleRequest("clear")?.action(front: "com.apple.Safari") == nil)
    }

    @MainActor @Test func theOtherWordsAreStillForTheServer() {
        #expect(!Session.isForServer("stop") && !Session.isForServer("Clear that."))
        #expect(Session.isForServer("scroll down"), "it needs the hands that a request needs")
        #expect(!Session.isForServer("  "))
    }
}

/// A page that scrolls and takes keys, and writes down what reached it.
@MainActor private final class Page: TargetReading, InputPerforming {
    var place = Place(found: true, role: "web area", app: "Safari", bundle: "com.apple.Safari")
    var performed: [Action] = []
    var looks = 0
    func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
        looks += 1
        reply(ControlReading(at: place, window: "Report", identity: ControlIdentity(process: 0, element: "page")))
    }
    func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) {
        performed.append(action)
        reply(.done)
    }
    func releaseAll() {}
}

/// The app and the real core, with a server that only listens.
@MainActor struct SimpleRequestTests {
    private let clock = ManualClock(), server = HostileServer(), page = Page(), microphone = FakeMicrophone(), ear = MadeUpEar()
    private let session: Session

    init() {
        session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: microphone, targets: page, input: page, link: server, clock: clock,
            destination: "test", hearing: ear)
        clock.advance(by: 5000)
    }

    private func connect(local: Bool = true) {
        server.onEvent?(.link(.connected))
        server.onEvent?(.connection(up: true))
        server.onEvent?(.ready(["v": 1, "epoch": 1, "resumed": true, "words": true, "local": .bool(local)]))
        session.pointer(at: ScreenPoint(x: 400, y: 600), display: 1)
        clock.advance(by: 100)
    }
    private func sent(_ track: String) -> [JSONValue] { server.sent.filter { $0.track == track }.map(\.payload) }
    private var typed: [String] { sent("maximus.typed").compactMap { $0["text"]?.string } }
    private var told: [JSONValue] { sent("maximus.control").filter { $0["event"] == "local" } }
    private var words: [JSONValue] { sent("maximus.words") }

    // MARK: Typed

    @Test func scrollingRunsWithoutTheServer() throws {
        connect()
        session.submit("Scroll down a little.")
        clock.advance(by: 2000)
        let step = try #require(page.performed.first)
        #expect(step.kind == .scroll && step.scroll.y == 200 && step.point == ScreenPoint(x: 400, y: 600))
        #expect(page.performed.count == 1 && typed.isEmpty, "the server is not asked")
        #expect(server.pictures == 0 && !session.isCapturing, "and gets no picture for it")
        let news = try #require(told.first)
        #expect(news["text"] == "Scroll down a little." && news["status"] == "done" && news["action"]?["dy"] == 200)
        #expect(!session.isBusy)
    }

    @Test func goingBackRunsInABrowser() throws {
        session.frontApp = { _ in "com.apple.Safari" }
        connect()
        session.submit("go back")
        clock.advance(by: 2000)
        #expect(page.performed.map(\.keys) == [["cmd", "["]] && typed.isEmpty)
    }

    @Test func goingBackInAnotherAppIsForTheServer() {
        session.frontApp = { _ in "com.apple.dt.Xcode" }
        connect()
        session.submit("go back")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed == ["go back"])
    }

    @Test func aLongerSentenceGoesToTheServerUnchanged() {
        connect()
        session.submit("scroll down and click Save")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && page.looks == 0)
        #expect(typed == ["scroll down and click Save"] && told.isEmpty)
    }

    @Test func duringWorkItIsACorrection() {
        connect()
        session.submit("make this a bar chart")
        server.task()
        session.submit("scroll down")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty)
        #expect(typed == ["make this a bar chart", "scroll down"])
    }

    @Test func whileARequestWaitsForItsAnswerItGoesAlong() {
        connect()
        session.submit("open the report")
        session.submit("scroll down")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed == ["open the report", "scroll down"])
    }

    @Test func aServerThatDoesNotKnowItGetsTheWords() {
        connect(local: false)
        session.submit("scroll down")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed == ["scroll down"])
    }

    /// The core decides, and it holds every step while the person's hands are on the computer.
    @Test func theCoreStillRefusesWhenThePersonHasTakenOver() {
        connect()
        session.personUsed(.mouse)
        session.submit("scroll down")
        clock.advance(by: 100)
        #expect(page.performed.isEmpty && page.looks == 0, "nothing ran, and nothing was read")
        #expect(typed == ["scroll down"], "the server gets it like any other request")
    }

    @Test func aHandOnTheMouseBeforeItRunsGivesItToTheServer() {
        connect()
        session.submit("scroll down")
        session.personUsed(.mouse)
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed == ["scroll down"] && told.isEmpty)
    }

    @Test func aPasswordFieldIsLeftAlone() {
        connect()
        page.place = Place(found: true, label: "Password", role: "text field", secure: true, app: "Safari")
        session.submit("scroll down")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed == ["scroll down"])
    }

    @Test func stopEndsIt() {
        connect()
        session.submit("scroll down")
        session.stop()
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed.isEmpty && told.isEmpty)
    }

    @Test func stopAndClearStayAsTheyWere() {
        connect()
        session.submit("clear the drawings")
        session.submit("Stop")
        #expect(typed.isEmpty && page.looks == 0)
        #expect(sent("maximus.control").contains { $0["event"] == "stop" })
    }

    // MARK: Spoken

    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) {
            clock.advance(by: 20)
            microphone.onSamples?((0..<320).map { $0.isMultiple(of: 2) ? level : -level })
        }
    }
    private func listen() {
        connect()
        session.listen()
        sound(0.001, ms: 1500)
    }
    private func say(_ parts: [String], end: String, isCut: Bool = false) {
        for part in parts {
            sound(0.2, ms: 300)
            ear.says(part)
        }
        sound(0.2, ms: 200)
        sound(0.001, ms: 520)
        ear.end(end, isCut: isCut)
    }
    private func text(_ message: JSONValue) -> String { message["text"]?.string ?? "" }

    @Test func aSpokenSentenceRunsWhenItIsOver() throws {
        listen()
        say(["scroll", "scroll down"], end: "Scroll down.")
        #expect(page.performed.isEmpty, "the cursor has to get there first")
        clock.advance(by: 2000)
        #expect(page.performed.map(\.kind) == [.scroll] && page.performed.first?.scroll.y == 500)
        #expect(typed.isEmpty && told.count == 1 && told.first?["text"] == "Scroll down.")
        // The server gets the end of the speech without its words, so it starts nothing of its own.
        #expect(words.map(text) == [""] && words.last?["final"] == true && words.last?["cut"] == nil)
    }

    @Test func aSentenceThatGoesOnIsSentAsAlways() {
        listen()
        say(["scroll down", "scroll down and click"], end: "Scroll down and click Save.")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && told.isEmpty && typed.isEmpty)
        #expect(words.map(text) == ["scroll down and click", "Scroll down and click Save."])
        #expect(words.last?["final"] == true)
    }

    @Test func anUnfinishedSentenceIsLeftToTheServer() {
        listen()
        say(["scroll down"], end: "scroll down", isCut: true)
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && told.isEmpty && typed.isEmpty)
        #expect(words.last.map(text) == "scroll down" && words.last?["cut"] == true)
    }

    @Test func spokenDuringWorkItIsACorrection() {
        listen()
        session.submit("make this a bar chart")
        server.task()
        say(["scroll down"], end: "Scroll down.")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && told.isEmpty)
        #expect(words.map(text) == ["scroll down", "Scroll down."], "nothing is held back during work")
    }

    @Test func spokenToAServerThatDoesNotKnowIt() {
        connect(local: false)
        session.listen()
        sound(0.001, ms: 1500)
        say(["scroll down"], end: "Scroll down.")
        clock.advance(by: 2000)
        #expect(page.performed.isEmpty && typed.isEmpty)
        #expect(words.last.map(text) == "Scroll down." && words.last?["final"] == true)
    }

    @Test func spokenStopAndClearGoToTheServerAsBefore() {
        listen()
        say(["clear"], end: "Clear the drawings.")
        clock.advance(by: 2000)
        #expect(words.last.map(text) == "Clear the drawings." && page.looks == 0)
    }
}
