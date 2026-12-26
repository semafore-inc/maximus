import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import Testing
import os

@testable import MaximusSignIn

/// A connection that does what the test says.
@MainActor final class Inner: ServerLink {
    var onEvent: ((ServerEvent) -> Void)?
    var connects = 0, disconnects = 0
    var needs: [Need] = []
    func need(_ need: Need) { needs.append(need) }
    func wait(_ why: ServerWait) { onEvent?(.link(.waiting(why))) }
    var sent: [String] = []
    func connect() {
        connects += 1
        onEvent?(.link(.connecting))
        onEvent?(.connection(up: false))
    }
    var paces: [Int?] = []
    func pace(_ rate: Int?) { paces.append(rate) }
    func disconnect() { disconnects += 1 }
    func send(track: String, payload: JSONValue) { sent.append(payload["text"]?.string ?? payload["event"]?.string ?? track) }
    func send(_ frame: CapturedFrame) {}
    var samples = 0
    func send(samples: [Float]) { self.samples += samples.count }
    func drop(_ why: Dropping) {}

    func comeUp() {
        onEvent?(.link(.connected))
        onEvent?(.connection(up: true))
    }
    func lose() {
        onEvent?(.link(.tryingAgain("Lost")))
        onEvent?(.connection(up: false))
    }
    func refuse(_ why: String) { onEvent?(.link(.refused(why))) }
    func task(_ state: String, ask: Int = 1, rev: Int = 1) {
        onEvent?(.task(["v": 1, "epoch": 1, "task": .string("t\(ask)"), "rev": .number(Double(rev)), "ask": .number(Double(ask)), "state": .string(state), "title": "Work"]))
    }
}

final class Door: ServerEntry {
    let state = OSAllocatedUnfairLock(initialState: (obstacle: String?.none, rests: 0))
    var obstacle: String? { state.withLock { $0.obstacle } }
    func rested() { state.withLock { $0.rests += 1 } }
    func enter() async throws -> Entrance { throw EntryProblem(.lost("Nobody asks here")) }
    func turnedAway(status: Int) -> WireEvent { .lost("Nobody asks here") }
    func hadToWait() {}
}

/// The session and the real core over a link that is only up while Maximus is used.
@MainActor struct UseLinkTests {
    private let clock = ManualClock()
    private let inner = Inner()
    private let door = Door()
    private let microphone = FakeMicrophone()
    private let session: Session
    private let link: UseLink

    /// The real one, until a test breaks it.
    private final class FailingCore: Core {
        private let core = RustCore()
        var fails = false
        func handle(_ eventJSON: String, nowMs: UInt64) -> String { fails ? "not json" : core.handle(eventJSON, nowMs: nowMs) }
    }
    private let core = FailingCore()

    init() { self.init(isLive: false) }
    private init(isLive: Bool) {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        link = UseLink(inner, entry: door, staying: Staying(isLive: isLive, quietMs: 300_000), clock: clock)
        session = Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer,
            link: link, clock: clock, destination: "test")
    }
    private func pass(seconds: UInt64) { clock.advance(by: seconds * 1000) }
    private func oneTask() {
        session.submit("Make it a bar chart")
        inner.comeUp()
        inner.task("working")
        inner.task("done", rev: 2)
    }

    // MARK: The rule

    @Test(arguments: [Need.nothing, .soon, .listening, .task]) func theRule(_ need: Need) {
        var staying = Staying(isLive: false, quietMs: 300)
        #expect(staying.answer(need, lastUse: nil) == (need == .task ? .yes : .no), "never only because the app runs")
        #expect(staying.answer(need, lastUse: 50) == (need == .task ? .yes : .until(350)))
        staying.isLive = true
        #expect(staying.answer(need, lastUse: nil) == .yes)
        staying.isAway = true
        #expect(staying.answer(need, lastUse: 50) == .no)
        staying.isLive = false
        #expect(staying.answer(need, lastUse: 50) == .no)
    }

    // MARK: Connecting

    @Test func nothingIsConnectedUntilSomebodyUsesIt() {
        session.connect()
        pass(seconds: 10_000)
        #expect(inner.connects == 0 && session.linkState == .resting)
        #expect(session.words.state == "Ready" && session.words.buttons == [.talk, .settings])
    }

    @Test func openingTheBarConnectsBeforeTheFirstWord() {
        session.connect()
        session.getReady()
        #expect(inner.connects == 1)
        inner.comeUp()
        #expect(session.words.state == "Ready")
        session.submit("Make it a bar chart")
        #expect(inner.connects == 1 && inner.sent == ["maximus.hello", "Make it a bar chart"])
        pass(seconds: 5)
        #expect(inner.disconnects == 0)
    }

    @Test func aRequestWaitsForTheConnection() {
        session.connect()
        session.submit("Make it a bar chart")
        #expect(inner.connects == 1 && inner.sent.isEmpty && session.words.state == "Connecting")
        inner.comeUp()
        #expect(inner.sent == ["maximus.hello", "Make it a bar chart"])
        inner.task("working")
        #expect(session.words.state == "Working")
    }

    @Test func theFirstWordsWaitForTheConnection() {
        session.connect()
        session.setMicrophone(on: true)
        #expect(inner.connects == 1)
        microphone.hear(FakeMicrophone.hum(16_000))
        #expect(inner.samples == 0)
        inner.comeUp()
        #expect(inner.samples == 16_000 && inner.sent.first == "maximus.hello")
        microphone.hear(FakeMicrophone.hum(1600))
        #expect(inner.samples == 17_600)
    }

    // MARK: Ending

    @Test func endsFiveMinutesAfterTheTaskWithoutAnError() {
        session.connect()
        oneTask()
        pass(seconds: 299)
        #expect(inner.disconnects == 0)
        pass(seconds: 2)
        #expect(inner.disconnects == 1 && session.linkState == .resting && session.words.state == "Ready" && session.problem == nil)
        #expect(door.state.withLock { $0.rests } == 1)
        pass(seconds: 10_000)
        #expect(inner.connects == 1 && inner.disconnects == 1)
        session.submit("And now a pie")
        inner.comeUp()
        #expect(inner.connects == 2 && inner.sent.last == "And now a pie")
    }

    /// The person can take as long as they like, and so can the work.
    @Test func neverEndsDuringATask() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.comeUp()
        for turn in 1...20 {
            inner.task("working", rev: turn)
            pass(seconds: 55)
        }
        #expect(inner.disconnects == 0)
    }

    @Test func anyUseStartsTheFiveMinutesAnew() {
        session.connect()
        oneTask()
        for _ in 0..<3 {
            pass(seconds: 200)
            session.getReady()
        }
        pass(seconds: 299)
        #expect(inner.connects == 1 && inner.disconnects == 0)
        pass(seconds: 2)
        #expect(inner.disconnects == 1)
    }

    /// A microphone that is only on uses up nothing: the connection ends, and until the next word all sound stays here.
    @Test func aMicrophoneThatHearsNothingKeepsNoConnection() {
        session.connect()
        session.setMicrophone(on: true)
        inner.comeUp()
        #expect(session.words.state == "Listening")
        pass(seconds: 301)
        #expect(inner.connects == 1 && inner.disconnects == 1 && session.linkState == .resting)
        #expect(session.microphone == .on && microphone.isOn && session.problem == nil)
        for _ in 0..<100 { microphone.hear([Float](repeating: 0, count: 16_000)) }
        pass(seconds: 3600)
        #expect(inner.connects == 1 && inner.samples == 0)
    }

    @Test func itListensFromTheStartAndTheFirstWordConnects() {
        session.connect()
        session.listen()
        #expect(session.microphone == .on && microphone.isOn && inner.connects == 0, "being on asks for nothing")
        microphone.hear([Float](repeating: 0, count: 20_000))
        #expect(inner.connects == 0)
        microphone.hear(FakeMicrophone.hum(16_000))
        #expect(inner.connects == 1 && inner.samples == 0)
        inner.comeUp()
        #expect(inner.samples >= 16_000, "and nothing of it is lost")
        #expect(session.microphone == .on && session.problem == nil)
    }

    /// More words than are kept. Half a sentence is worse than none.
    @Test func whenTheConnectionTakesTooLongItAsksToSayItAgain() {
        session.connect()
        session.listen()
        microphone.hear([Float](repeating: 0, count: 20_000))
        for _ in 0..<10 { microphone.hear(FakeMicrophone.hum(16_000)) }
        inner.comeUp()
        inner.onEvent?(.ready(["v": 1, "epoch": 1]))
        #expect(inner.samples == 0 && inner.connects == 1)
        #expect(session.problem == "Maximus is connected now. Please say that again." && session.microphone == .on)
    }

    @Test(arguments: [true, false]) func aLockedScreenEndsItAtOnce(_ isLive: Bool) {
        let test = UseLinkTests(isLive: isLive)
        let (session, inner) = (test.session, test.inner)
        session.connect()
        session.submit("Make it a bar chart")
        inner.comeUp()
        inner.task("working")
        session.setMicrophone(on: true)
        session.screen(isAway: true)
        #expect(inner.connects == 1 && inner.disconnects == 1 && session.linkState == .resting)
        #expect(session.microphone == .resting && !microphoneIsOn(test) && !session.isCapturing && session.problem?.contains("locked") == true)
        session.getReady()
        test.pass(seconds: 1000)
        #expect(inner.connects == 1)
        session.screen(isAway: false)
        #expect(inner.connects == (isLive ? 2 : 1))
        #expect(session.microphone == .on && microphoneIsOn(test), "it comes back by itself")
    }
    private func microphoneIsOn(_ test: UseLinkTests) -> Bool { test.microphone.isOn }

    @Test func aLockWithoutWorkSaysNothing() {
        session.connect()
        session.setMicrophone(on: true)
        inner.comeUp()
        session.screen(isAway: true)
        #expect(session.microphone == .resting && session.problem == nil)
    }

    /// What ended while the screen was locked is told on the next connection, and nothing goes to one that is ending.
    @Test func theServerHearsLaterThatALockStoppedTheTask() throws {
        let test = UseLinkTests(isLive: true)
        let (session, inner) = (test.session, test.inner)
        session.connect()
        inner.comeUp()
        session.submit("Make it a bar chart")
        inner.task("working")
        let bar = try #require(PracticeWorld.find("Bar"))
        inner.onEvent?(.action([
            "v": 1, "epoch": 1, "task": "t1", "rev": 1, "id": "a", "frame": 1, "display": 1, "ask": 1, "kind": "click",
            "x": .number(bar.centre.x), "y": .number(bar.centre.y), "target": Target(label: bar.label, role: bar.role).json,
        ]))
        let before = inner.sent.count
        session.screen(isAway: true)
        #expect(inner.sent.count == before, "\(inner.sent.dropFirst(before)) would be lost")
        test.pass(seconds: 1000)
        session.screen(isAway: false)
        inner.comeUp()
        let later = inner.sent.dropFirst(before)
        #expect(later.first == "maximus.hello" && later.contains("maximus.result") && later.contains("stop"), "\(later)")
    }

    @Test func aFailedCoreIsNeverConnectedAgain() {
        let test = UseLinkTests(isLive: true)
        test.session.connect()
        test.inner.comeUp()
        test.core.fails = true
        test.session.escape()
        test.session.screen(isAway: true)
        test.session.screen(isAway: false)
        #expect(test.session.hasFailed && test.inner.connects == 1)
    }

    @Test func withTheLiveScreenItStaysConnected() {
        let test = UseLinkTests(isLive: true)
        test.session.connect()
        #expect(test.inner.connects == 1)
        test.inner.comeUp()
        test.pass(seconds: 100_000)
        test.oneTask()
        test.pass(seconds: 100_000)
        #expect(test.inner.connects == 1 && test.inner.disconnects == 0)
    }

    /// The time of a session is counted, so a pause does not keep one open. It comes back when the person goes on.
    @Test func turningItOffAndOnCountsAtOnce() {
        session.connect()
        #expect(inner.connects == 0)
        link.stay(isLive: true)
        #expect(inner.connects == 1)
        inner.comeUp()
        pass(seconds: 100_000)
        #expect(inner.disconnects == 0)
        link.stay(isLive: false)
        pass(seconds: 299)
        #expect(inner.disconnects == 0, "a request may follow")
        pass(seconds: 2)
        #expect(inner.disconnects == 1 && session.linkState == .resting)
        link.stay(isLive: false)
        session.screen(isAway: true)
        link.stay(isLive: true)
        #expect(inner.connects == 1, "nobody can see it")
        session.screen(isAway: false)
        #expect(inner.connects == 2)
    }

    @Test func thePaceIsHandedOn() {
        link.pace(5)
        link.pace(nil)
        #expect(inner.paces == [5, nil])
    }

    // MARK: When it does not work

    @Test func aTaskGoesOnOverANewConnection() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.comeUp()
        inner.task("working")
        inner.lose()
        pass(seconds: 200)
        #expect(inner.disconnects == 0 && session.words.state == "Trying again")
        inner.comeUp()
        pass(seconds: 9)
        #expect(inner.disconnects == 0)
    }

    /// Each attempt uses up a part of the day.
    @Test func nobodyTriesForeverForNothing() {
        session.connect()
        oneTask()
        pass(seconds: 100)
        inner.lose()
        pass(seconds: 201)
        #expect(inner.disconnects == 1 && session.linkState == .resting)
        #expect(door.state.withLock { $0.rests } == 0, "that session was no good one")
    }

    // MARK: A server that is starting

    /// A large model takes up to 42 minutes, and the person has asked for something.
    @Test func aRequestWaitsAsLongAsTheServerStarts() {
        session.connect()
        session.submit("Make it a bar chart")
        for minute in 0..<42 {
            inner.wait(.starting(minutes: 42 - minute))
            #expect(session.words.headline.contains("Maximus is starting") && session.words.state == "Starting")
            pass(seconds: 60)
        }
        #expect(inner.disconnects == 0 && inner.connects == 1)
        inner.comeUp()
        #expect(session.problem == "Maximus is ready now. Please ask again.")
        #expect(!inner.sent.contains("Make it a bar chart"), "nothing old may begin by itself")
        // Time to ask again.
        pass(seconds: 200)
        #expect(inner.disconnects == 0)
        session.submit("Make it a line chart")
        #expect(inner.sent.last == "Make it a line chart")
        pass(seconds: 1)
        #expect(session.problem == nil || session.problem != "Trying again")
    }

    @Test func aRequestThatWaitedForAMomentGoesOut() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: 1))
        pass(seconds: 40)
        inner.comeUp()
        #expect(inner.sent.contains("Make it a bar chart") && session.problem == nil)
    }

    @Test func stopEndsTheWait() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: 12))
        #expect(session.words.buttons == [.stop, .settings])
        session.stop()
        #expect(inner.disconnects == 1 && session.linkState == .resting)
        pass(seconds: 3600)
        #expect(inner.connects == 1)
        // What was asked for before does not come back.
        session.getReady()
        inner.comeUp()
        #expect(!inner.sent.contains("Make it a bar chart") && session.problem == nil)
    }

    /// The first seconds of a start look like any other connection.
    @Test func stopEndsAnAttemptThatHasNoAnswerYet() {
        session.connect()
        session.submit("Make it a bar chart")
        #expect(session.linkState == .connecting)
        session.stop()
        #expect(inner.disconnects == 1 && session.linkState == .resting)
        pass(seconds: 3600)
        #expect(inner.connects == 1)
        session.getReady()
        inner.comeUp()
        #expect(!inner.sent.contains("Make it a bar chart"))
    }

    /// The server did not start in time, and the person tries again. What they asked for before that is old.
    @Test func retryAfterALongWaitBringsNothingOldBack() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: nil))
        pass(seconds: 240)
        inner.refuse(ServerWait.starting(minutes: nil).overWords)
        #expect(session.words.buttons == [.retry, .settings] && session.words.headline == ServerWait.starting(minutes: nil).overWords)
        session.connect()
        #expect(inner.connects == 2)
        inner.comeUp()
        #expect(!inner.sent.contains("Make it a bar chart"))
        #expect(session.problem == "Maximus is ready now. Please ask again.")
    }

    /// The app gave up an hour ago. What is asked now is new, and only that goes out.
    @Test(arguments: ["nothing", "stop", "talk"]) func aNewRequestAfterAGiveUpIsSent(between: String) {
        session.connect()
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: nil))
        if between == "talk" { session.setMicrophone(on: true) }
        pass(seconds: 240)
        inner.refuse(ServerWait.starting(minutes: nil).overWords)
        if between == "stop" { session.stop() }
        pass(seconds: 3600)
        session.submit("Open the report")
        #expect(inner.connects == 2)
        pass(seconds: 2)
        inner.comeUp()
        #expect(inner.sent.contains("Open the report") && !inner.sent.contains("Make it a bar chart"))
        #expect(session.problem == nil)
    }

    /// The core keeps only the newest. How long ago the person asked for something else does not matter.
    @Test func theNewestRequestCounts() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: nil))
        pass(seconds: 50)
        session.submit("Open the report")
        pass(seconds: 50)
        inner.comeUp()
        #expect(inner.sent.contains("Open the report") && !inner.sent.contains("Make it a bar chart"))
        #expect(session.problem == nil)
    }

    /// In the first seconds nobody knows yet that the server is starting.
    @Test func aRequestThatWaitsCanBeStoppedWhileItConnects() {
        session.connect()
        session.submit("Make it a bar chart")
        #expect(session.linkState == .connecting && session.words.buttons == [.stop, .settings])
        session.stop()
        #expect(inner.disconnects == 1 && !session.words.buttons.contains(.stop))
        inner.comeUp()
        #expect(!inner.sent.contains("Make it a bar chart"))
    }

    /// Also with a request that would wait for as long as it takes. It does not go out later either.
    @Test func aPauseEndsTheWait() {
        let test = Self(isLive: true)
        test.session.connect()
        test.session.submit("Make it a bar chart")
        test.inner.wait(.starting(minutes: 12))
        test.session.pauseScreen(true)
        test.link.stay(isLive: false)
        #expect(test.inner.disconnects == 1 && test.session.linkState == .resting)
        test.pass(seconds: 3600)
        #expect(test.inner.connects == 1)
        test.session.pauseScreen(false)
        test.link.stay(isLive: true)
        #expect(test.inner.connects == 2)
        test.inner.comeUp()
        #expect(!test.inner.sent.contains("Make it a bar chart"))
    }

    /// The request waits all the same, whatever the connection is doing at that moment.
    @Test(arguments: ["connecting", "trying again", "refused", "after a wait"]) func aPauseDropsARequestInEveryState(_ state: String) {
        let test = Self(isLive: true)
        test.session.connect()
        test.session.submit("Make it a bar chart")
        if state == "after a wait" { test.inner.wait(.starting(minutes: 1)) }
        if state == "trying again" || state == "after a wait" { test.inner.lose() }
        if state == "refused" { test.inner.refuse("No time left") }
        test.pass(seconds: 5)
        test.session.pauseScreen(true)
        test.link.stay(isLive: false)
        test.pass(seconds: 5)
        test.session.connect()
        test.inner.comeUp()
        #expect(!test.inner.sent.contains("Make it a bar chart"))
    }

    /// Words from before the connection are a request like any other. What is said afterwards is a new one.
    @Test func aPauseDropsTheFirstWordsToo() {
        session.connect()
        session.setMicrophone(on: true)
        microphone.hear(FakeMicrophone.hum(8000))
        session.pauseScreen(true)
        microphone.hear(FakeMicrophone.hum(4000))
        inner.comeUp()
        #expect(inner.samples == 0 && session.microphone == .on)
        microphone.hear()
        #expect(inner.samples == 0, "nor is anything else, before the person goes on")
        session.pauseScreen(false)
        microphone.hear()
        #expect(inner.samples > 0)
    }

    /// The first words after a rest make a connection, but not while the screen is paused.
    @Test func whoeverSpeaksDuringAPauseDoesNotConnect() {
        var notices = 0
        session.onSpokeInPause = { notices += 1 }
        session.connect()
        session.listen()
        session.pauseScreen(true)
        let needs = inner.needs.count
        microphone.hear()
        #expect(notices == 1 && inner.needs.count == needs && inner.connects == 0 && inner.samples == 0)
        session.pauseScreen(false)
        microphone.hear()
        #expect(inner.connects == 1)
    }

    /// The person has given it up, so nobody asks for it again.
    @Test func afterAPauseNobodyAsksForTheOldRequest() {
        let test = Self(isLive: true)
        test.session.connect()
        test.session.submit("Make it a bar chart")
        test.inner.wait(.starting(minutes: 2))
        test.inner.lose()
        test.session.pauseScreen(true)
        test.pass(seconds: 100)
        test.inner.comeUp()
        #expect(test.session.problem == nil)
    }

    @Test func aPauseWithoutARequestChangesNothingElse() {
        let test = Self(isLive: true)
        test.session.connect()
        test.inner.lose()
        test.session.setMicrophone(on: true)
        test.session.pauseScreen(true)
        #expect(!test.session.log.contains { $0.contains("You stopped it") })
        test.inner.comeUp()
        test.inner.onEvent?(.ready(["v": 1, "epoch": 1]))
        #expect(test.session.microphone == .on)
    }

    /// Five minutes without a connection, and then nobody waits for it any more.
    @Test func aRequestDoesNotOutliveTheAttempts() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.lose()
        pass(seconds: 400)
        #expect(session.linkState == .resting)
        session.getReady()
        inner.comeUp()
        #expect(!inner.sent.contains("Make it a bar chart"))
    }

    /// Whoever only opened the bar may have done so by accident, and a server that starts costs somebody money.
    @Test func lookingAtTheBarWaitsForFiveMinutes() {
        session.connect()
        session.getReady()
        inner.wait(.starting(minutes: 12))
        pass(seconds: 299)
        #expect(inner.disconnects == 0)
        pass(seconds: 2)
        #expect(inner.disconnects == 1 && session.linkState == .resting)
        // A wish in the last moment counts, before the server answers again.
        session.getReady()
        inner.wait(.cannotStart)
        pass(seconds: 280)
        session.submit("Make it a bar chart")
        pass(seconds: 301)
        #expect(inner.disconnects == 1)
    }

    /// The network can be gone for a moment in all that time.
    @Test func aShortTroubleDoesNotEndTheWait() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.wait(.starting(minutes: 30))
        pass(seconds: 1200)
        inner.lose()
        pass(seconds: 60)
        inner.wait(.starting(minutes: 9))
        pass(seconds: 1200)
        #expect(inner.disconnects == 0)
    }

    @Test func theMicrophoneIsNotOpenForMinutes() {
        session.connect()
        session.setMicrophone(on: true)
        inner.wait(.starting(minutes: 12))
        #expect(session.microphone == .off)
        session.setMicrophone(on: true)
        #expect(session.microphone == .off && inner.needs.last == .listening)
        pass(seconds: 20)
        inner.comeUp()
        #expect(session.problem == "Maximus is ready now. Please ask again.")
        inner.onEvent?(.ready(["v": 1, "epoch": 1]))
        #expect(session.microphone == .on, "it comes back by itself")
    }

    /// Nobody asked for anything, so there is nothing to ask again.
    @Test func aMicrophoneThatCameByItselfIsNoRequest() {
        session.connect()
        session.listen()
        session.getReady()
        inner.wait(.starting(minutes: 2))
        #expect(session.microphone == .off)
        inner.comeUp()
        inner.onEvent?(.ready(["v": 1, "epoch": 1]))
        #expect(session.problem == nil && session.microphone == .on)
    }

    @Test(arguments: [false, true]) func aLockedScreenEndsTheWait(_ isLive: Bool) {
        let test = Self(isLive: isLive)
        test.session.connect()
        test.session.submit("Make it a bar chart")
        test.inner.wait(.starting(minutes: 12))
        test.session.screen(isAway: true)
        #expect(test.inner.disconnects == 1 && test.session.linkState == .resting)
        test.session.screen(isAway: false)
        #expect(test.inner.connects == (isLive ? 2 : 1))
    }

    /// Somebody else has the place. Nothing but the person asks for it again.
    @Test func aPlaceThatWasGivenAwayComesBackWithAWish() {
        session.connect()
        session.setMicrophone(on: true)
        inner.comeUp()
        inner.needs = []
        inner.wait(.madeRoom)
        inner.onEvent?(.connection(up: false))
        #expect(session.microphone == .off && inner.needs.isEmpty)
        #expect(session.words.headline.contains("Somebody else") && session.words.buttons == [.talk, .settings])
        for place in 0..<20 { session.pointer(at: ScreenPoint(x: Double(place), y: 1), display: 1) }
        #expect(inner.needs.isEmpty)
        session.connect()
        #expect(inner.needs == [.soon])
        session.setMicrophone(on: true)
        #expect(session.microphone == .on && inner.needs.last == .listening)
    }

    @Test func aRefusalStaysAndOnlyThePersonTriesAgain() {
        session.connect()
        session.submit("Make it a bar chart")
        inner.refuse("No time left")
        session.getReady()
        #expect(inner.connects == 1)
        session.setMicrophone(on: true)
        #expect(inner.connects == 2, "pressing Talk is a new try")
        inner.refuse("No time left")
        for place in 0..<50 {
            session.pointer(at: ScreenPoint(x: Double(place), y: 1), display: 1)
            microphone.hear(FakeMicrophone.hum(1600))
            pass(seconds: 60)
        }
        #expect(inner.connects == 2 && session.linkState == .refused("No time left"))
        session.connect()
        #expect(inner.connects == 3)
    }

    @Test func aMissingSignInIsSaidBeforeAnybodyAsks() {
        door.state.withLock { $0.obstacle = "Sign in first" }
        session.connect()
        #expect(session.linkState == .refused("Sign in first") && session.words.state == "Not connected")
        session.submit("Make it a bar chart")
        #expect(inner.connects == 0)
        door.state.withLock { $0.obstacle = nil }
        session.connect()
        #expect(session.linkState == .resting)
    }

    /// With the microphone on, the session still has something to say while it shuts down.
    @Test(arguments: [true, false]) func nothingComesAfterTheEnd(_ isListening: Bool) {
        session.connect()
        oneTask()
        if isListening { session.setMicrophone(on: true) }
        session.shutDown()
        let ends = inner.disconnects
        session.screen(isAway: true)
        session.screen(isAway: false)
        pass(seconds: 1000)
        #expect(inner.connects == 1 && inner.disconnects == ends && door.state.withLock { $0.rests } == 0)
    }
}
