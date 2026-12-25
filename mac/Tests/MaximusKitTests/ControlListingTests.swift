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
    private let session: Session

    init() {
        lister = FakeLister(clock)
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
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
