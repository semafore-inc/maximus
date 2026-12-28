import AppKit
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import SwiftUI
import Testing

@testable import MaximusUI

/// The choice, the pause and what the bar shows, with the real core, a made-up screen and no server.
@MainActor struct LiveViewModelTests {
    private let store: MemorySettings
    private let clock = ManualClock()
    private let made: Made

    /// The real one, until a test breaks it.
    private final class FailingCore: Core {
        private let core: RustCore
        var fails = false
        init(_ settings: JSONValue) { core = RustCore(settings: settings) }
        func handle(_ eventJSON: String, nowMs: UInt64) -> String { fails ? "not json" : core.handle(eventJSON, nowMs: nowMs) }
    }

    @MainActor private final class Made {
        var cores: [FailingCore] = []
        var screens: [FakeScreen] = []
        var links: [Snapshots.NoLink] = []
        var stays: [Bool] = []
        var wishes: [LiveWish] = []
    }

    init() {
        var settings = AppSettings()
        settings.destination = .server(address: "maximus.example.com")
        (settings.finishedSetup, settings.askedLiveScreen, settings.liveScreen) = (true, true, true)
        self.init(settings)
    }
    private init(_ settings: AppSettings) { (store, made) = (MemorySettings(settings), Made()) }

    private func start(isAway: Bool = false, waitsForBar: Bool = false) -> AppModel {
        AppModel(
            store: store, permissions: FakePermissions(.all()), clock: clock, canConnect: true, isAway: isAway, waitsForBar: waitsForBar, makeLive: make)
    }
    private var make: (LiveWish) -> LiveComputer {
        { [made, clock] wish in
            let computer = PracticeComputer(world: PracticeWorld(), clock: clock), screen = FakeScreen(), link = Snapshots.NoLink()
            let core = FailingCore(wish.settings.core)
            made.cores.append(core)
            made.screens.append(screen)
            made.links.append(link)
            made.wishes.append(wish)
            return LiveComputer(
                session: Session(
                    core: core, screen: screen, microphone: FakeMicrophone(), targets: computer, input: computer,
                    link: link, clock: clock, destination: "maximus.example.com"),
                tryOut: nil, start: {}, end: {}, stay: { made.stays.append($0) })
        }
    }
    private func ready() {
        made.links.last?.onEvent?(.link(.connected))
        made.links.last?.onEvent?(.connection(up: true))
        made.links.last?.onEvent?(.ready(["v": 1, "epoch": 1, "live": true]))
    }
    private var isOn: Bool { made.screens.last?.isOn == true }

    /// All three have to be true, and an old file has none of the two new ones.
    @Test func onlyAClearChoiceCounts() throws {
        for (has, asked, finished) in [(true, true, false), (true, false, true), (false, true, true)] {
            var settings = AppSettings()
            (settings.liveScreen, settings.askedLiveScreen, settings.finishedSetup) = (has, asked, finished)
            #expect(!settings.isLive && settings.core["view"] == "request")
        }
        #expect(store.load().isLive && store.load().core["view"] == "live")
        let old = try JSONDecoder().decode(AppSettings.self, from: Data(#"{"finishedSetup":true,"liveScreen":true}"#.utf8))
        #expect(!old.isLive && !old.askedLiveScreen && !old.screenPaused)
        let kept = try JSONDecoder().decode(AppSettings.self, from: JSONEncoder().encode(store.load()))
        #expect(kept == store.load())
    }

    @Test func choosingItInSettingsCountsAtOnce() {
        let model = start()
        ready()
        #expect(isOn)
        model.chooseLive(false)
        #expect(!isOn && made.stays.last == false && made.screens.count == 1, "nothing is made anew, so a task goes on")
        model.chooseLive(true)
        #expect(isOn && made.stays.last == true)
    }

    @Test func aPauseStaysWhenTheAppStartsAgain() {
        let first = start()
        ready()
        first.pauseScreen(true)
        #expect(!isOn && store.load().screenPaused && made.stays.last == false)
        first.quit()
        let second = start()
        ready()
        #expect(!isOn && second.session.isPaused)
        second.pauseScreen(false)
        #expect(isOn && !store.load().screenPaused && made.stays.last == true)
    }

    /// Another server and a failed core both mean a new session.
    @Test func aPauseAndALockedScreenHoldForEveryNewSession() {
        let model = start(isAway: true)
        ready()
        #expect(!isOn)
        model.useServer(address: "other.example.com", token: "")
        ready()
        #expect(!isOn && made.screens.count == 2)
        model.screen(isAway: false)
        #expect(isOn)
        model.pauseScreen(true)
        model.useServer(address: "third.example.com", token: "")
        ready()
        #expect(!isOn && made.screens.count == 3 && model.session.isPaused)
    }

    @Test func aPauseAfterAFailureCanBeEnded() {
        let model = start()
        ready()
        made.screens.last?.onFailure?(CaptureFailure("The screen could not be read", .lasting))
        #expect(model.session.isPaused && !store.load().screenPaused)
        model.pauseScreen(false)
        #expect(isOn && !model.session.isPaused)
    }

    /// macOS has a button of its own to end the pictures. It counts like Pause.
    @Test func endingItWithTheButtonOfMacOSIsThePersonsOwnPause() {
        let model = start()
        ready()
        made.screens.last?.onFailure?(CaptureFailure("You ended it", .ended))
        #expect(model.session.isPaused && store.load().screenPaused && made.stays.last == false)
        #expect(model.session.problem == "You ended it")
        model.useServer(address: "other.example.com", token: "")
        ready()
        #expect(!isOn && made.screens.count == 2)
        model.quit()
        let next = start()
        ready()
        #expect(!isOn && next.session.isPaused)
        next.pauseScreen(false)
        #expect(isOn && !store.load().screenPaused && made.stays.last == true)
    }

    /// Nothing is sent, so there is nothing to stay connected for.
    @Test func aPauseThatMaximusMadeEndsTheConnectionToo() {
        let model = start()
        ready()
        made.screens.last?.onFailure?(CaptureFailure("The screen could not be read", .lasting))
        #expect(made.stays.last == false && model.session.isPaused && !store.load().screenPaused)
        model.pauseScreen(false)
        #expect(made.stays.last == true)
    }

    @Test func everyNewSessionKnowsWhyTheMacCountsAsLocked() {
        let model = start()
        model.screen(isAway: true, why: "This Mac does not say it")
        model.useServer(address: "other.example.com", token: "")
        ready()
        #expect(!isOn && model.session.looking == .off("This Mac does not say it"))
        model.screen(isAway: false)
        #expect(isOn)
    }

    /// "Hide Others" in another app takes away every window that lets it.
    @Test func noPanelOfMaximusCanBeHidden() {
        #expect(!OwnPanel(content: Text("Yes")).canHide)
        #expect(!BarWindow(model: start()).panel.canHide)
    }

    /// The words about the pictures have to be there while they go out.
    @Test func withoutTheBarOnTheScreenNoPictureIsSent() {
        let model = start(waitsForBar: true)
        var isSeen = false
        let bar = BarWindow(model: model) { _ in isSeen }
        func tell() { NotificationCenter.default.post(name: NSWindow.didChangeOcclusionStateNotification, object: bar.panel) }
        ready()
        tell()
        #expect(!isOn)
        isSeen = true
        tell()
        #expect(isOn)
        isSeen = false
        tell()
        #expect(!isOn)
        isSeen = true
        tell()
        #expect(isOn)
        // Nobody told of it, so it is noticed with the next picture, and that one does not leave.
        model.onPicture = { bar.look() }
        isSeen = false
        let before = made.links.last?.pictures
        made.screens.last?.give()
        #expect(!isOn && made.links.last?.pictures == before)
    }

    /// The bar brings its own look. Nobody has to remember to join the two, and without a bar there is no picture.
    @Test func theBarIsLookedAtWithoutAnybodyJoiningTheTwo() {
        let model = AppModel(store: store, permissions: FakePermissions(.all()), clock: clock, canConnect: true, makeLive: make)
        ready()
        #expect(!isOn)
        var isSeen = true
        let bar = BarWindow(model: model) { _ in isSeen }
        #expect(isOn, "it says so itself")
        var asked = 0
        model.onPicture = { asked += 1 }
        isSeen = false
        let before = made.links.last?.pictures
        made.screens.last?.give()
        #expect(!isOn && made.links.last?.pictures == before && asked == 1)
        // This one is made, but never put on the screen.
        isSeen = true
        bar.look()
        #expect(isOn)
        isSeen = false
        bar.hide()
        #expect(!isOn)
    }

    @Test func afterAFailureNothingKeepsTheConnection() {
        let model = start()
        ready()
        made.cores.last?.fails = true
        model.session.escape()
        #expect(model.session.hasFailed)
        model.pauseScreen(true)
        model.pauseScreen(false)
        #expect(made.stays.last == false)
    }

    /// A lock that nobody told of is noticed with the first picture after it, and that one does not leave.
    @Test func eachPictureAsksWhetherTheScreenIsLocked() {
        let model = start()
        var isLocked = false
        model.onPicture = { [unowned model] in if isLocked { model.screen(isAway: true) } }
        ready()
        made.screens.last?.give()
        let before = made.links.last?.pictures ?? 0
        #expect(before > 0)
        isLocked = true
        made.screens.last?.give()
        #expect(made.links.last?.pictures == before && !isOn)
    }

    @Test func noPictureLeavesBeforeTheBarIsThere() {
        let model = start(waitsForBar: true)
        ready()
        #expect(!isOn && model.needsStrip)
        model.bar(isShown: true)
        #expect(isOn)
        model.bar(isShown: false)
        #expect(!isOn)
    }

    @Test func withoutAServerThereIsNoLiveView() {
        let model = start()
        model.choose(.notChosen)
        #expect(made.wishes.last?.settings.isLive == false)
        model.change { $0.corner = .left }
        ready()
        #expect(!isOn && store.load().isLive, "the choice is kept for the next server")
    }

    /// One press on the bar itself, without opening anything.
    @Test func theBarOffersPauseWhilePicturesLeaveAndContinueAfterIt() {
        let (model, _, _) = Snapshots.pretendServer(isLive: true)
        #expect(model.session.screenSwitch == .pause)
        model.pauseScreen(true)
        #expect(model.session.screenSwitch == .goOn && model.session.isPaused)
        model.pauseScreen(false)
        #expect(model.session.screenSwitch == .pause)
        #expect(ScreenSwitch.pause.label != ScreenSwitch.goOn.label && ScreenSwitch.pause.words == "Pause")
    }

    @Test func withoutPicturesThereIsNothingToPause() {
        #expect(Snapshots.pretendServer().model.session.screenSwitch == nil)
    }

    /// Whoever pauses wants nothing from the server, so a start that costs somebody money must not go on for it.
    @Test(arguments: [ServerWait.starting(minutes: 12), .full, .cannotStart]) func aPauseEndsTheWaitForAServer(_ wait: ServerWait) {
        let (model, link, _) = Snapshots.pretendServer(isLive: true)
        link.onEvent?(.link(.waiting(wait)))
        link.onEvent?(.connection(up: false))
        #expect(model.session.canPause && model.session.words.buttons.contains(.stop))
        model.pauseScreen(true)
        #expect(model.session.isPaused && model.session.words.buttons == [.retry, .settings])
        guard case .refused = model.session.linkState else { return #expect(Bool(false), "nobody asks any more") }
    }

    /// The words have to be there in full, at every size, and also while the bar is minimised.
    @Test(arguments: TextSize.allCases) func theBarHasRoomForTheWords(_ size: TextSize) throws {
        let model = Snapshots.pretendServer(size: size, isLive: true).model
        let words = "Your screen is being sent to maximus.example.com all the time"
        #expect(model.session.looking == .sending(words) && model.needsStrip)
        func height(_ view: some View) -> CGFloat { NSHostingView(rootView: view.textSize(size)).fittingSize.height }
        let sending = height(SendingRow(model: model).frame(width: 380 * size.scale))
        #expect(sending > 10)
        let minimised = OwnPanel(content: BarRoot(model: model))
        let full = try #require(minimised.contentView?.fittingSize)
        model.isMinimised = true
        let strip = OwnPanel(content: BarRoot(model: model))
        let small = try #require(strip.contentView?.fittingSize)
        #expect(small.height < full.height && small.width < full.width && small.height > 20)
    }
}
