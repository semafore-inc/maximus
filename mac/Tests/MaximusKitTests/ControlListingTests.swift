import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// Answers when the test says so.
@MainActor final class FakeLister: ControlListing {
    private var reply: (@MainActor (ControlReadingEnd) -> Void)?
    private(set) var begun: [UInt64] = []
    private(set) var stops = 0
    let clock: ManualClock
    init(_ clock: ManualClock) { self.clock = clock }

    var isReading: Bool { reply != nil }
    func list(display: Int, reply: @escaping @MainActor (ControlReadingEnd) -> Void) {
        #expect(self.reply == nil, "one at a time")
        self.reply = reply
        begun.append(clock.nowMs)
    }
    func stop() { stops += 1 }

    static func controls(_ names: [String]) -> [ListedControl] {
        names.enumerated().map { ListedControl(label: $1, role: "button", point: ScreenPoint(x: Double(100 * $0), y: 5)) }
    }
    func end(_ names: String...) { end(.whole(ControlList(Self.controls(names), began: begun.last ?? 0, ended: clock.nowMs))) }
    func end(_ end: ControlReadingEnd) {
        let reply = reply
        self.reply = nil
        reply?(end)
    }
}

/// When the controls are read, and which picture a list belongs to.
@MainActor struct ListKeeperTests {
    private let clock = ManualClock()
    private let lister: FakeLister
    private let keeper: ListKeeper
    private final class Given { var lists: [(frame: Int, names: [String])] = [] }
    private let given = Given()

    init() {
        lister = FakeLister(clock)
        keeper = ListKeeper(lister, clock: clock) { [given] in given.lists.append(($0, $1.map(\.label))) }
        clock.advance(by: 10_000)
        keeper.turn(on: true)
    }

    private func picture(_ number: Int) { keeper.received(number, display: 1, takenAt: clock.nowMs) }
    private func read(_ names: String..., for ms: UInt64 = 50) {
        clock.advance(by: ms)
        lister.end(.whole(ControlList(FakeLister.controls(names), began: lister.begun.last ?? 0, ended: clock.nowMs)))
    }

    @Test func aStillScreenGetsItsListOnceItWasQuiet() {
        picture(1)
        read("Send")
        #expect(given.lists.isEmpty, "a change could still be on its way")
        clock.advance(by: ListKeeper.quietMs)
        #expect(given.lists.map(\.frame) == [1] && given.lists[0].names == ["Send"])
        clock.advance(by: 60_000)
        #expect(lister.begun.count == 1, "nothing changes, so nothing is read")
    }

    @Test func aChangeInTheMeantimeMeansNoListForThatPicture() {
        picture(1)
        read("Send")
        clock.advance(by: 100)
        picture(2)
        clock.advance(by: 340)
        #expect(given.lists.isEmpty && lister.begun.count == 1)
        clock.advance(by: 10)
        #expect(lister.begun.count == 2 && lister.begun[1] == lister.begun[0] + 500, "at most twice a second")
        read("Stop")
        clock.advance(by: ListKeeper.quietMs)
        #expect(given.lists.map(\.frame) == [2] && given.lists[0].names == ["Stop"])
    }

    /// A clock or a film never stands still. The same list before and after a picture is one for it as well.
    @Test func aMovingScreenGetsAListIfTheControlsStay() {
        picture(1)
        read("Send")
        for number in 2...6 {
            clock.advance(by: 80)
            picture(number)
        }
        clock.advance(by: 50)
        #expect(lister.isReading)
        read("Send")
        #expect(given.lists.map(\.frame) == [6], "the newest that was taken between the two")
        clock.advance(by: 80)
        picture(7)
        clock.advance(by: 400)
        read("Send", "Undo")
        picture(8)
        clock.advance(by: 300)
        #expect(given.lists.count == 1, "a new control may have come before or after picture 7")
    }

    @Test func aPictureRightAfterTheFirstReadingDoesNotCount() {
        picture(1)
        read("Send")
        clock.advance(by: 90)
        picture(2)
        clock.advance(by: 360)
        clock.advance(by: 10)
        picture(3)
        read("Send")
        #expect(given.lists.isEmpty, "the app knew of a change before the picture showed it")
    }

    @Test func nothingFromBeforeCounts() {
        picture(1)
        clock.advance(by: 20)
        keeper.forget()
        #expect(lister.stops == 1)
        read("Diary")
        clock.advance(by: 1000)
        #expect(given.lists.isEmpty)
        picture(2)
        read("Send")
        keeper.forget()
        clock.advance(by: 1000)
        #expect(given.lists.isEmpty)
        keeper.turn(on: false)
        picture(3)
        clock.advance(by: 1000)
        #expect(lister.begun.count == 2, "nobody wants a list")
    }

    @Test func aStepComesFirst() {
        picture(1)
        keeper.hold(true)
        #expect(lister.stops == 1)
        lister.end(.none(.stopped))
        clock.advance(by: 5000)
        #expect(lister.begun.count == 1)
        keeper.hold(false)
        #expect(lister.begun.count == 2, "the picture is still the newest")
        read("Send")
        clock.advance(by: 300)
        #expect(given.lists.map(\.frame) == [1])
    }

    /// The step moved everything, and the list after it only happens to be the same as the one before.
    @Test func aListFromBeforeAStepProvesNothingAfterIt() {
        picture(1)
        read("Send")
        keeper.hold(true)
        clock.advance(by: 200)
        picture(2)
        clock.advance(by: 200)
        keeper.hold(false)
        clock.advance(by: 100)
        #expect(lister.isReading)
        read("Send")
        #expect(given.lists.isEmpty, "picture 2 was taken in the middle of the step")
        clock.advance(by: ListKeeper.quietMs)
        #expect(given.lists.map(\.frame) == [2], "nothing has moved since")
    }

    /// It was all read, but the step had already begun.
    @Test(arguments: [true, false]) func aReadingThatAStepCameIntoDoesNotCount(_ isOver: Bool) {
        picture(1)
        keeper.hold(true)
        if isOver { keeper.hold(false) }
        read("Send")
        clock.advance(by: 300)
        #expect(given.lists.isEmpty)
        if !isOver { keeper.hold(false) }
        clock.advance(by: 500)
        #expect(lister.begun.count == 2, "the picture can still have its list")
    }

    @Test func aFailedReadingWaitsForTheNextPicture() {
        picture(1)
        lister.end(.none(.slow))
        clock.advance(by: 5000)
        #expect(lister.begun.count == 1 && given.lists.isEmpty)
        picture(2)
        #expect(lister.begun.count == 2)
    }

    @Test func withoutATimeOnlyAQuietScreenCounts() {
        func picture(_ number: Int) { keeper.received(number, display: 1, takenAt: nil) }
        picture(1)
        read("Send")
        clock.advance(by: 200)
        picture(2)
        clock.advance(by: 300)
        read("Send")
        #expect(given.lists.isEmpty)
        clock.advance(by: 300)
        #expect(given.lists.map(\.frame) == [2])
    }
}

/// The same with the real core and a server that a test plays.
@MainActor struct ControlNamesTests {
    private let clock = ManualClock()
    private let server = HostileServer()
    private let screen = FakeScreen()
    private let lister: FakeLister
    private let world = PracticeWorld()
    private let session: Session

    init() {
        lister = FakeLister(clock)
        let computer = PracticeComputer(world: world, clock: clock)
        session = Session(
            core: RustCore(settings: ["view": "live"]), screen: screen, microphone: FakeMicrophone(), targets: computer, input: computer,
            link: server, clock: clock, destination: "maximus.example.com", controls: lister)
    }

    private func start(names: Bool = true) {
        server.onEvent?(.link(.connected))
        session.connect()
        server.onEvent?(.ready(.fields(["v": 1, "epoch": 1, "resumed": true, "live": true, "names": .bool(names)])))
    }
    private var lists: [JSONValue] { server.sent.filter { $0.track == "maximus.names" }.map(\.payload) }

    @Test func aRequestBringsAListAndTheLiveViewAloneDoesNot() {
        start()
        screen.give(takenAt: clock.nowMs)
        clock.advance(by: 1000)
        #expect(screen.isOn && lister.begun.isEmpty)
        session.submit("Please start")
        server.task()
        screen.give(takenAt: clock.nowMs)
        #expect(lister.isReading)
        lister.end("Send", "")
        clock.advance(by: 300)
        #expect(lists.count == 1)
        #expect(lists.first?["controls"]?.array?.first == ["label": "Send", "role": "button", "x": 0, "y": 5])
        #expect(lists.first?["controls"]?.array?.count == 2)
        #expect(!session.log.joined().contains("Send"))
    }

    /// A picture was held back, so the last one no longer shows what the apps say now.
    @Test func aPictureThatIsMissingEndsTheList() {
        start()
        session.submit("Please start")
        server.task()
        screen.give(takenAt: clock.nowMs)
        clock.advance(by: 20)
        lister.end("Send")
        clock.advance(by: 100)
        screen.onMissing?()
        clock.advance(by: 1000)
        #expect(lists.isEmpty)
        screen.give(takenAt: clock.nowMs)
        lister.end("Send")
        clock.advance(by: 300)
        #expect(lists.count == 1, "the next one has its list again")
    }

    /// Reads and works only when the test says so.
    private final class SlowComputer: TargetReading, InputPerforming {
        let computer: PracticeComputer
        var reading: (() -> Void)?, step: (() -> Void)?
        init(_ computer: PracticeComputer) { self.computer = computer }
        func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
            reading = { [computer] in computer.read(check, reply: reply) }
        }
        func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) {
            step = { [computer] in computer.perform(action, expecting: expecting, reply: reply) }
        }
        func releaseAll() { computer.releaseAll() }
    }

    /// While a question waits, nothing is read for a step, and the picture gets its list.
    @Test func aQuestionDoesNotKeepTheNamesAway() {
        world.press("tab-Draft")
        world.set("priya@example.com", for: "to")
        start()
        session.submit("Please start")
        server.task()
        screen.give(takenAt: clock.nowMs)
        server.click("a1", on: "Send")
        clock.advance(by: 400)
        #expect(session.approval != nil && lister.stops == 1)
        lister.end(.none(.stopped))
        clock.advance(by: 500)
        #expect(lister.isReading && lister.begun.count == 2)
    }

    /// Stop comes while a step still reads its control, which then never answers.
    @Test func afterAStopTheNextRequestHasItsNames() {
        let slow = SlowComputer(PracticeComputer(world: PracticeWorld(), clock: clock))
        let session = session(slow)
        start()
        session.submit("Please start")
        server.task()
        server.click("a1", on: "Bar")
        clock.advance(by: 1000)
        #expect(slow.reading != nil)
        session.stop()
        session.submit("Something else")
        server.task(epoch: 2, ask: 2)
        clock.advance(by: 1000)
        let begun = lister.begun.count
        if lister.isReading { lister.end(.none(.stopped)) }
        screen.give(takenAt: clock.nowMs)
        clock.advance(by: 1000)
        #expect(session.isCapturing && lister.isReading && lister.begun.count > begun)
    }

    private func session(_ slow: SlowComputer) -> Session {
        Session(
            core: RustCore(settings: ["view": "live"]), screen: screen, microphone: FakeMicrophone(), targets: slow, input: slow,
            link: server, clock: clock, destination: "maximus.example.com", controls: lister)
    }

    /// While a step reads its control, and again while it happens, no app is asked for its names.
    @Test func aStepComesBeforeTheNames() throws {
        let slow = SlowComputer(PracticeComputer(world: PracticeWorld(), clock: clock))
        let session = session(slow)
        start()
        session.submit("Please start")
        server.task()
        screen.give(takenAt: clock.nowMs)
        #expect(lister.isReading && lister.stops == 0)

        server.click("a1", on: "Bar")
        clock.advance(by: 1000)
        let read = try #require(slow.reading)
        #expect(lister.stops == 1, "its control comes first")
        lister.end(.none(.stopped))
        screen.give(takenAt: clock.nowMs)
        clock.advance(by: 1000)
        #expect(lister.begun.count == 1, "the control is still being read")
        read()
        let step = try #require(slow.step)
        let begun = lister.begun.count
        if lister.isReading { lister.end(.none(.stopped)) }
        screen.give(takenAt: clock.nowMs)
        clock.advance(by: 1000)
        #expect(lister.begun.count == begun, "the step is still under way")
        step()
        clock.advance(by: 1000)
        #expect(lister.begun.count > begun, "and then the names are read again")
        withExtendedLifetime(session) {}
    }

    @Test func aServerThatDoesNotAskCostsNothing() {
        start(names: false)
        session.submit("Please start")
        server.task()
        screen.give(takenAt: clock.nowMs)
        clock.advance(by: 5000)
        #expect(screen.isOn && lister.begun.isEmpty)
    }

    @Test(arguments: ["pause", "lock", "password", "hide", "forget", "stop"]) func whatEndsThePicturesEndsTheList(_ what: String) {
        start()
        session.submit("Please start")
        server.task()
        clock.advance(by: 10)
        screen.give(takenAt: clock.nowMs)
        #expect(lister.isReading)
        switch what {
        case "pause": session.pauseScreen(true)
        case "lock": session.screen(isAway: true)
        case "password": session.passwordField(focused: true)
        case "hide": session.appsHidden()
        case "forget": session.clearMemory()
        default: session.stop()
        }
        #expect(lister.stops >= 1)
        lister.end("Diary")
        clock.advance(by: 400)
        #expect(lists.isEmpty)
    }
}
