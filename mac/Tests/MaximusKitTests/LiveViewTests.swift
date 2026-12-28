import Foundation
import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// The screen is sent for as long as the person wants, also without a request. With the real core, a made-up screen and a
/// server that a test plays.
@MainActor struct LiveViewTests {
    let clock = ManualClock()
    let server = HostileServer()
    let screen = FakeScreen()
    let session: Session

    init() { self.init(view: "live") }
    private init(view: String, isPaused: Bool = false, isAway: Bool = false, core: (any Core)? = nil) {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        session = Session(
            core: core ?? RustCore(settings: ["view": .string(view)]), screen: screen, microphone: FakeMicrophone(), targets: computer,
            input: computer, link: server, clock: clock, destination: "maximus.example.com")
        session.pauseScreen(isPaused)
        session.screen(isAway: isAway)
    }

    private func ready(live: Bool = true, rate: Int? = nil) {
        server.onEvent?(.ready(.fields(["v": 1, "epoch": 1, "resumed": true, "live": .bool(live), "rate": rate.map { .number(Double($0)) }])))
    }
    private func connect() {
        server.onEvent?(.link(.connected))
        session.connect()
    }
    private func start() {
        connect()
        ready()
    }
    private func seen(_ frame: Int, rate: Int? = nil) {
        server.onEvent?(.seen(.fields(["v": 1, "epoch": 1, "frame": .number(Double(frame)), "rate": rate.map { .number(Double($0)) }])))
    }
    private var views: [String] { server.sent.filter { $0.track == "maximus.view" }.compactMap { $0.payload["view"]?.string } }

    @Test func itRunsWithoutARequestAndSaysSoAllTheTime() {
        connect()
        #expect(!screen.isOn, "the server has not said that it knows the live view")
        #expect(session.looking == .off("Getting ready. Your screen is not being sent"))
        ready()
        #expect(screen.isOn && server.pictures == 1)
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com all the time"))
        #expect(views == ["live"])
        // Pictures alone are no work: nothing waits for them, and nothing is kept back because of them.
        #expect(!session.isBusy && server.needs.allSatisfy { $0 == .nothing })
        // A still screen that the server goes on confirming runs for hours.
        for _ in 0..<1000 {
            clock.advance(by: 5000)
            seen(1)
        }
        #expect(screen.isOn && server.pictures == 1)
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com all the time"))
    }

    @Test func aRequestIsWorkAlsoWhileItRuns() {
        start()
        session.submit("Please start")
        #expect(session.isBusy)
        server.task()
        #expect(session.isBusy && screen.isOn)
        session.stop()
        #expect(!session.isBusy)
        #expect(session.isCapturing && screen.isOn, "Stop ends the task and not the live view")
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com all the time"))
    }

    @Test func whatNobodyAnswersIsNoWorkForEver() {
        start()
        session.submit("Please start")
        for _ in 0..<15 {
            clock.advance(by: 5000)
            seen(1)
        }
        #expect(!session.isBusy)
        session.submit("Please start")
        server.task(ask: 2, state: "ignored")
        #expect(!session.isBusy)
    }

    /// Stop drops the picture that waits. On a still screen no other would come, and the server would go on with an old one.
    @Test func afterStopThePictureComesAgain() {
        start()
        server.task()
        let before = server.pictures
        session.stop()
        clock.advance(by: 1)
        #expect(server.pictures == before + 1 && screen.isOn)
    }

    @Test func aServerThatConfirmsNothingGetsNoMore() {
        start()
        clock.advance(by: 15_000)
        #expect(!screen.isOn && !session.isCapturing)
        #expect(session.looking == .off("The server does not answer, so the live view is off. Ask for something to start it"))
        #expect(views == ["live", "off"])
    }

    @Test func aServerThatDoesNotKnowItGetsARequestOnly() {
        connect()
        ready(live: false)
        #expect(!screen.isOn && views.isEmpty)
        #expect(session.looking == .off("This server has no live view. It sees your screen only while it works on a request"))
        session.submit("Please start")
        #expect(screen.isOn)
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com for this request"))
    }

    /// Nobody who did not choose it gets it, whatever the server says.
    @Test func withoutTheChoiceNothingIsSentBetweenRequests() {
        let test = LiveViewTests(view: "request")
        test.start()
        #expect(!test.screen.isOn && test.session.looking == .no && test.views.last != "live")
    }

    // MARK: Pause

    @Test func aPauseEndsItUntilThePersonGoesOn() {
        start()
        session.pauseScreen(true)
        #expect(!screen.isOn && !session.isCapturing && session.isPaused)
        #expect(session.looking == .off("Paused. Your screen is not being sent"))
        #expect(views == ["live", "off"])
        let before = server.pictures
        screen.give()
        #expect(server.pictures == before)
        server.onEvent?(.connection(up: false))
        server.onEvent?(.connection(up: true))
        ready()
        clock.advance(by: 100_000)
        #expect(!screen.isOn, "a new connection does not end a pause")
        session.pauseScreen(false)
        #expect(screen.isOn && !session.isPaused)
    }

    /// The words of the core say so only if the live view was chosen.
    @Test func aPauseHoldsForRequestsToo() {
        let test = LiveViewTests(view: "request", isPaused: true)
        test.start()
        test.session.submit("Please start")
        #expect(!test.screen.isOn)
        #expect(test.session.looking == .off("Paused. Your screen is not being sent"))
    }

    @Test func aPauseIsKeptAcrossStarts() {
        let test = LiveViewTests(view: "live", isPaused: true)
        test.start()
        #expect(!test.screen.isOn && test.session.isPaused)
        test.session.pauseScreen(false)
        #expect(test.screen.isOn)
    }

    // MARK: A whole picture

    /// The server has just deleted every picture, and a still screen brings no new one.
    @Test func afterForgettingTheServerGetsANewPicture() {
        start()
        let before = server.pictures
        session.clearMemory()
        clock.advance(by: 1)
        #expect(server.sent.last?.payload["event"]?.string == "clear_memory")
        #expect(screen.isOn && server.pictures == before + 1)
        clock.advance(by: 5000)
        #expect(server.pictures == before + 1, "once")
    }

    @Test func forgettingDuringAPauseSendsNoPicture() {
        start()
        session.pauseScreen(true)
        let before = server.pictures
        session.clearMemory()
        clock.advance(by: 1000)
        #expect(!screen.isOn && server.pictures == before)
    }

    /// The server counts only pictures that come after it heard what they are for, also if they never stopped.
    @Test func everyViewThatStartsBringsANewPicture() {
        let test = LiveViewTests(view: "request")
        test.start()
        test.session.submit("Please start")
        test.server.task()
        test.clock.advance(by: 1)
        #expect(test.views == ["off", "request"] && test.server.pictures == 1, "one is enough if the pictures just began")
        var settings = AppSettings()
        (settings.liveScreen, settings.askedLiveScreen, settings.finishedSetup) = (true, true, true)
        test.session.apply(settings)
        #expect(test.views == ["off", "request", "live"])
        test.clock.advance(by: 1)
        #expect(test.screen.isOn && test.server.pictures == 2)
        test.session.pauseScreen(true)
        test.clock.advance(by: 1)
        #expect(test.views.last == "off" && test.server.pictures == 2)
        test.session.pauseScreen(false)
        test.clock.advance(by: 1)
        #expect(test.views.last == "live" && test.server.pictures == 3)
    }

    // MARK: Lock and sleep

    @Test func aLockedScreenEndsItAndItComesBackByItself() {
        start()
        session.screen(isAway: true)
        #expect(!screen.isOn && server.away == [true])
        #expect(session.problem == nil, "there was nothing to ask for again")
        session.screen(isAway: false)
        #expect(screen.isOn && server.away == [true, false])
    }

    @Test func aRequestThatALockedScreenEndsIsNamed() {
        start()
        session.submit("Please start")
        server.task()
        session.screen(isAway: true)
        #expect(!session.isBusy)
        #expect(session.problem == "The screen was locked or went to sleep, so Maximus stopped. Please ask again.")
    }

    @Test func aSessionThatBeginsBehindALockedScreenSendsNothing() {
        let test = LiveViewTests(view: "live", isAway: true)
        test.start()
        #expect(!test.screen.isOn)
        test.session.screen(isAway: false)
        #expect(test.screen.isOn)
    }

    /// A core cannot know either by itself, so it hears both before its first connection.
    @Test func everyCoreHearsOfTheScreenFirst() throws {
        let core = Recorder()
        let test = LiveViewTests(view: "live", isPaused: true, core: core)
        test.session.connect()
        #expect(core.events.first == ["event": "screen", "paused": true, "available": true])
        #expect(core.events.dropFirst().first?["to"]?.string == "maximus.example.com")
        #expect(core.events.count { $0["event"]?.string == "screen" } == 1)
    }

    // MARK: What the app itself holds back

    /// The bar is where it says so. Without the bar there is no picture.
    @Test func whatCannotBeShownIsNotSent() {
        session.sendingIsShown(false)
        start()
        #expect(session.isCapturing && !screen.isOn && server.pictures == 0)
        session.sendingIsShown(true)
        #expect(screen.isOn && server.pictures == 1)
        session.sendingIsShown(false)
        screen.give()
        #expect(!screen.isOn && server.pictures == 1 && server.dropped.last == .requestOver)
    }

    @Test func aPasswordFieldRestsIt() {
        start()
        session.passwordField(focused: true)
        #expect(!screen.isOn && session.looking == .resting)
        session.sendingIsShown(false)
        session.passwordField(focused: false)
        #expect(!screen.isOn)
        session.sendingIsShown(true)
        #expect(screen.isOn)
    }

    /// The server still has the picture with the app in it, and on a still screen no other one would come.
    @Test func hidingAnAppSendsANewPicture() {
        start()
        session.appsHidden()
        clock.advance(by: 1)
        #expect(server.dropped.contains(.appHidden) && server.pictures == 2 && screen.isOn)
        // Not while nothing may be sent.
        session.pauseScreen(true)
        session.appsHidden()
        clock.advance(by: 1)
        #expect(!screen.isOn && server.pictures == 2)
    }

    /// macOS has a button of its own for this, so it must not begin again by itself.
    @Test func afterAFailureThePersonStartsItAgain() {
        start()
        screen.onFailure?(CaptureFailure("The system stopped the screen picture", .lasting))
        #expect(session.isPaused && !session.isCapturing && session.problem == "The system stopped the screen picture")
        clock.advance(by: 100_000)
        #expect(!screen.isOn)
        session.pauseScreen(false)
        #expect(screen.isOn && session.problem == nil)
    }

    // MARK: Pictures that end by themselves

    private func fail(_ kind: CaptureFailure.Kind = .passing) { screen.onFailure?(CaptureFailure("It broke", kind)) }
    private let trying = Looking.off("Your screen could not be read. Trying again. It is not being sent")

    /// As just after waking, or when a display is unplugged.
    @Test func aPassingFailureIsTriedAgainAndSaid() {
        start()
        fail()
        #expect(!screen.isOn && !session.isPaused && session.looking == trying && session.problem == nil)
        clock.advance(by: 999)
        #expect(!screen.isOn)
        clock.advance(by: 1)
        #expect(screen.isOn && server.pictures == 2 && session.problem == nil)
        #expect(session.looking == .sending("Your screen is being sent to maximus.example.com all the time"))
    }

    /// Pictures come back by themselves then, so the person can say no to that.
    @Test func itCanBePausedWhileItIsOnlyInterrupted() {
        start()
        #expect(session.canPause)
        fail()
        #expect(session.canPause && !session.looking.isOn)
        session.pauseScreen(true)
        #expect(!session.canPause)
        clock.advance(by: 100_000)
        #expect(!screen.isOn)
        session.pauseScreen(false)
        session.screen(isAway: true, why: "This Mac does not say it")
        #expect(session.canPause)
        session.screen(isAway: false)
        server.onEvent?(.connection(up: false))
        #expect(session.canPause && !screen.isOn, "it comes back with the connection")
    }

    @Test func nothingCanBePausedIfNoPictureWillCome() {
        let test = LiveViewTests(view: "request")
        test.start()
        #expect(!test.session.canPause)
        connect()
        ready(live: false)
        #expect(session.looking != .no && !session.canPause, "this server never gets a live view")
    }

    @Test func itIsTriedOnlyAFewTimes() {
        start()
        for wait: UInt64 in [1000, 2000, 4000] {
            fail()
            #expect(!screen.isOn && session.looking == trying)
            clock.advance(by: wait)
            #expect(screen.isOn, "a picture that comes in between does not make it endless")
        }
        fail()
        #expect(!screen.isOn && session.isPaused && session.problem == "It broke")
        clock.advance(by: 100_000)
        #expect(!screen.isOn)
        // The person's own Continue begins with all tries.
        session.pauseScreen(false)
        fail()
        clock.advance(by: 1000)
        #expect(screen.isOn && !session.isPaused)
    }

    @Test func failuresFarApartAreNotCountedTogether() {
        start()
        for _ in 0..<10 {
            fail()
            clock.advance(by: 1000)
            #expect(screen.isOn && !session.isPaused)
            for _ in 0..<20 {
                clock.advance(by: 5000)
                seen(server.pictures)
            }
        }
    }

    @Test func nothingIsTriedWhileNobodySeesTheScreen() {
        start()
        fail()
        session.screen(isAway: true)
        clock.advance(by: 100_000)
        #expect(!screen.isOn && !session.isPaused)
        session.screen(isAway: false)
        start()
        #expect(screen.isOn && !session.isPaused)
    }

    /// At a lock, the pictures can end before the notice about it comes. So the lock is read then, and before each try.
    @Test(arguments: [true, false]) func aLockThatNobodyToldOfIsReadBeforeATry(_ isLockedAtOnce: Bool) {
        start()
        let session = session
        var isLocked = isLockedAtOnce
        session.onPicture = { if isLocked { session.screen(isAway: true) } }
        fail()
        isLocked = true
        let before = server.pictures
        clock.advance(by: 100_000)
        #expect(!screen.isOn && !session.isPaused && server.pictures == before)
        session.onPicture = nil
        session.screen(isAway: false)
        start()
        #expect(screen.isOn)
    }

    @Test func whatForbidsPicturesForbidsATryToo() {
        start()
        fail()
        session.passwordField(focused: true)
        clock.advance(by: 1000)
        #expect(!screen.isOn && session.looking == .resting)
        session.passwordField(focused: false)
        #expect(screen.isOn)
        fail()
        session.sendingIsShown(false)
        clock.advance(by: 2000)
        #expect(!screen.isOn)
        session.sendingIsShown(true)
        #expect(screen.isOn)
        fail()
        session.pauseScreen(true)
        clock.advance(by: 100_000)
        #expect(!screen.isOn)
    }

    @Test func theEndEndsThePictures() {
        start()
        session.shutDown()
        #expect(!screen.isOn)
    }

    @Test func nothingIsTriedAfterTheEnd() {
        start()
        fail()
        session.shutDown()
        clock.advance(by: 100_000)
        #expect(!screen.isOn)
    }

    /// It is the person's own pause, also for a request.
    @Test(arguments: ["live", "request"]) func whatThePersonEndedIsNeverTriedAgain(_ view: String) {
        let test = LiveViewTests(view: view)
        test.start()
        if view == "request" {
            test.session.submit("Please start")
            test.server.task()
        }
        #expect(test.screen.isOn)
        var told: [Bool] = []
        test.session.onEnded = { told.append($0) }
        test.fail(.ended)
        #expect(!test.screen.isOn && test.session.isPaused && told == [true] && test.session.problem == "It broke")
        test.clock.advance(by: 100_000)
        #expect(!test.screen.isOn && test.session.isPaused)
    }

    @Test func aRequestGoesOnAfterAPassingFailure() {
        let test = LiveViewTests(view: "request")
        test.start()
        test.session.submit("Please start")
        test.server.task()
        test.fail()
        #expect(!test.screen.isOn && test.session.isBusy)
        test.clock.advance(by: 1000)
        #expect(test.screen.isOn && test.session.isBusy && !test.session.isPaused)
    }

    /// Without an answer about the lock, nothing is sent, and the person is told why.
    @Test(arguments: ["live", "request"]) func theBarSaysWhyAMacCountsAsLocked(_ view: String) {
        let test = LiveViewTests(view: view)
        test.start()
        test.session.screen(isAway: true, why: "This Mac does not say it")
        #expect(!test.screen.isOn && test.session.looking == .off("This Mac does not say it"))
        test.session.screen(isAway: true)
        #expect(test.session.looking != .off("This Mac does not say it"))
        test.session.screen(isAway: true, why: "This Mac does not say it")
        test.session.screen(isAway: false)
        #expect(test.session.looking != .off("This Mac does not say it"))
    }

    // MARK: How many

    @Test func theLowerRateCounts() {
        session.connect()
        ready(rate: 5)
        #expect(server.paces.last == .some(5))
        seen(1, rate: 2)
        #expect(server.paces.last == .some(2) && server.pictures == 1, "the pictures go on as they are")
        seen(1, rate: 30)
        #expect(server.paces.last == .some(10))
        #expect(session.pictureNumbers.sends && session.pictureNumbers.rate == 10, "the person can see the rate in use")
        session.pauseScreen(true)
        #expect(server.paces.last == .some(nil))
        #expect(!session.pictureNumbers.sends && session.pictureNumbers.rate == nil)
    }

    @Test func whatTheCoreSaysIsRead() throws {
        #expect(try CoreEffect(["effect": "capture", "on": true]) == .capture(Sending(view: .request)))
        // A view from a newer core shows at least as much.
        #expect(try CoreEffect(["effect": "capture", "on": true, "view": "other", "rate": 1e300]) == .capture(Sending(view: .request)))
        #expect(
            try CoreEffect(["effect": "capture", "on": true, "view": "live", "text": "All", "to": "x", "rate": 5])
                == .capture(Sending(view: .live, text: "All", rate: 5)))
        #expect(
            try CoreEffect(["effect": "capture", "on": false, "why": "paused", "text": "Paused", "view": "live"])
                == .capture(Sending(text: "Paused", why: "paused")))
        #expect(throws: (any Error).self) { try CoreEffect(["effect": "capture", "view": "live"]) }
    }
}
