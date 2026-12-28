import AppKit
import MaximusDemo
import MaximusKit
import MaximusRustCore
import SwiftUI
import Testing

@testable import MaximusUI

/// None of these show a window, and no event is ever posted: they are handed to the window directly.
@MainActor @Suite(.serialized) struct UITests {
    let clock = ManualClock()

    private func story(_ settings: AppSettings = AppSettings()) -> (model: AppModel, demo: Demo) { Snapshots.withStory(settings, clock: clock) }
    private func model(_ settings: AppSettings = AppSettings()) -> AppModel { story(settings).model }

    private func commandD(own: Bool) throws -> NSEvent {
        let event = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 2, keyDown: true))
        event.flags = .maskCommand
        if own { event.setIntegerValueField(.eventSourceUserData, value: OwnEvents.tag) }
        return try #require(NSEvent(cgEvent: event))
    }

    @Test func aWindowDropsWhatMaximusItselfSends() throws {
        #expect(OwnPanel.accepts(try commandD(own: false)))
        #expect(!OwnPanel.accepts(try commandD(own: true)))
        var switches = 0
        let panel = OwnPanel(content: Text("Yes"))
        panel.onVoiceSwitch = { switches += 1 }
        #expect(panel.performKeyEquivalent(with: try commandD(own: true)))
        panel.sendEvent(try commandD(own: true))
        #expect(switches == 0)
        #expect(panel.performKeyEquivalent(with: try commandD(own: false)))
        #expect(switches == 1)
    }

    private final class PretendPanel: NSWindow {
        var isKey = false
        var isShown = false
        override var isKeyWindow: Bool { isKey }
        override var isVisible: Bool { isShown }
    }

    /// Windows that only say that they have the keyboard. None is shown.
    @Test func theKeyboardKeeperFollowsTheWindows() {
        let window = PretendPanel(contentRect: .zero, styleMask: [], backing: .buffered, defer: true)
        let other = PretendPanel(contentRect: .zero, styleMask: [], backing: .buffered, defer: true)
        let keeper = KeyboardKeeper { [window, other] }
        window.isKey = true
        NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: window)
        #expect(keeper.keyboard.isHeld)
        #expect(!keeper.keyboard.giveUp(), "a window that the person brought to the front keeps it")
        // macOS says so while the window still counts as having it.
        NotificationCenter.default.post(name: NSWindow.didResignKeyNotification, object: window)
        #expect(!keeper.keyboard.isHeld && keeper.keyboard.giveUp())
        other.isKey = true
        NotificationCenter.default.post(name: NSWindow.didResignKeyNotification, object: window)
        #expect(keeper.keyboard.isHeld, "it went to another of its windows")
    }

    /// Started from the Finder, Maximus is the app in front, and without the bar every key would still go to it.
    @Test func theAppBeforeComesBackToTheFront() {
        var isOwn = true, handed = 0
        let window = PretendPanel(contentRect: .zero, styleMask: [.titled], backing: .buffered, defer: true)
        let front = AppInFront(isMaximus: { isOwn }, handBack: { handed += 1; return true }, isReturnDown: { false })
        let keeper = KeyboardKeeper(front: front) { [window] }
        #expect(keeper.keyboard.giveUp() && handed == 1 && keeper.keyboard.isLeaving)
        NotificationCenter.default.post(name: NSApplication.didResignActiveNotification, object: nil)
        isOwn = false
        #expect(!keeper.keyboard.isLeaving)
        #expect(keeper.keyboard.giveUp() && handed == 1, "another app is in front already")
        isOwn = true
        window.isShown = true
        keeper.keyboard.giveUp()
        #expect(handed == 1 && !keeper.keyboard.isLeaving, "the person has the settings open")
    }

    @Test func whoWasInFrontIsTheLastOtherAppThatStillRuns() {
        #expect(AppInFront.next(last: 7, isUsable: { _ in true }, below: [8, 9]) == 7)
        #expect(AppInFront.next(last: 7, isUsable: { $0 != 7 }, below: [8, 9]) == 8)
        #expect(AppInFront.next(last: nil, isUsable: { $0 == 9 }, below: [8, 9]) == 9)
        #expect(AppInFront.next(last: nil, isUsable: { _ in true }, below: []) == nil)
    }

    @Test func theOverlayNeverTakesTheKeyboard() {
        let panel = OwnPanel(content: Text("Note"))
        #expect(panel.canBecomeKey)
        panel.ignoresMouseEvents = true
        #expect(!panel.canBecomeKey)
    }

    private final class NothingToTry: TryingOut {
        let outcome = ""
        let picture: CGImage? = nil
        let isBusy = false
    }

    private final class SilentLink: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var sent: [(track: String, payload: JSONValue)] = []
        var disconnects = 0
        func connect() { onEvent?(.connection(up: true)) }
        func disconnect() { disconnects += 1 }
        func send(track: String, payload: JSONValue) { sent.append((track, payload)) }
        func send(_ frame: CapturedFrame) {}
        func send(samples: [Float]) {}
        func drop(_ why: Dropping) {}
    }

    private final class FailingCore: Core {
        let inner = RustCore()
        var hasFailed = false
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            hasFailed ? #"[{"effect":"bar","state":"failed","text":""}]"# : inner.handle(eventJSON, nowMs: nowMs)
        }
    }

    /// The "computer" in here is a made-up one, so nothing real is reached.
    @Test func restartMakesANewCoreAndConnectionAndPassesNothingOn() throws {
        var cores: [FailingCore] = []
        var links: [SilentLink] = []
        var ended = 0
        let model = AppModel(
            store: MemorySettings(), permissions: FakePermissions(), clock: clock
        ) { [clock] _ in
            cores.append(FailingCore())
            links.append(SilentLink())
            let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
            let session = Session(
                core: cores.last!, screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer,
                link: links.last!, clock: clock, destination: "test")
            return LiveComputer(session: session, tryOut: NothingToTry(), start: {}, end: { ended += 1 })
        }
        links[0].onEvent?(.ready(["v": 1, "epoch": 0, "resume": "old-token"]))
        model.press(.restart)
        #expect(cores.count == 1, "a working core is never replaced")
        cores[0].hasFailed = true
        model.session.escape()
        #expect(model.session.bar == .failed)
        let old = model.session
        model.press(.restart)
        #expect(cores.count == 2 && ended == 1 && model.session !== old && !model.session.hasFailed)
        #expect(links[0].onEvent == nil && links[0].disconnects >= 1, "the old connection reaches nothing")
        #expect(links[1].sent.first { $0.track == "maximus.hello" } != nil)
        #expect(!links[1].sent.contains { $0.payload.text.contains("old-token") })
    }

    @Test func minimisingKeepsTheTaskGoing() throws {
        let (model, demo) = story()
        demo.server.play(try #require(Story.chapters.first))
        for _ in 0..<3000 where model.session.bar != .working { clock.advance(by: 20) }
        #expect(model.session.bar == .working)
        model.toggleBar()
        #expect(model.isMinimised && model.session.bar == .working)
        model.toggleBar()
        #expect(!model.isMinimised && model.fieldRequests == 1)
        model.press(.stop)
        #expect(!model.isMinimised && model.session.bar == .idle)
    }

    @Test func escapeTwiceWithinASecondStops() throws {
        let (model, demo) = story()
        demo.server.play(try #require(Story.chapters.first))
        for _ in 0..<3000 where model.session.bar != .working { clock.advance(by: 20) }
        model.escape()
        #expect(model.stopHint && model.session.bar == .working)
        clock.advance(by: 400)
        model.escape()
        #expect(!model.stopHint && model.session.bar == .idle)
    }

    @Test func theMicrophoneCanBeMutedInEveryState() {
        let model = model()
        model.switchVoiceAndTyping()
        #expect(model.session.microphone == .on)
        model.switchVoiceAndTyping()
        #expect(model.session.microphone == .off && model.fieldRequests == 1)
    }

    @Test func aTakenShortcutIsSaid() {
        let model = model()
        model.onShortcut = { _ in false }
        model.change { $0.shortcut = Shortcut.choices.last ?? $0.shortcut }
        #expect(model.problem?.contains("Another app") == true)
    }

    /// Texts that take long to lay out, as many as a server may send while one of them is drawn. Stop waits for that.
    @Test(arguments: ["\u{600}", "aב", "مرحبا ", "नमस्ते ", "👨‍👩‍👧‍👦", "\n"]) func aFloodOfWordsIsDrawnQuickly(_ piece: String) throws {
        let text = String(repeating: piece, count: 200)
        let (model, link, _) = Snapshots.pretendServer()
        let session = model.session
        session.submit("Draw")
        link.onEvent?(.task(["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": .string(text)]))
        let views: [NSView] = [
            NSHostingView(rootView: OverlayView(session: session).frame(width: 1400, height: 900)), NSHostingView(rootView: BarRoot(model: model)),
        ]
        let windows = views.map { view in
            let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
            window.isReleasedWhenClosed = false
            window.contentView = view
            view.layoutSubtreeIfNeeded()
            return window
        }
        var times: [Double] = []
        for round in 0..<40 {
            // 200 a second for 50 ms.
            for number in 0..<10 {
                link.onEvent?(.action([
                    "v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": .string("\(round)-\(number)"), "frame": 1, "display": 1,
                    "kind": "note", "text": .string("\(round)\(number)" + text), "x": .number(Double(number * 90)), "y": .number(Double(round * 20)),
                ]))
            }
            link.onEvent?(.task([
                "v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": .string("\(round)" + text),
            ]))
            let start = LongTextTests.cpuMs()
            RunLoop.main.run(until: Date())
            views.forEach { $0.layoutSubtreeIfNeeded() }
            times.append(LongTextTests.cpuMs() - start)
        }
        #expect(session.drawings.count == 64)
        withExtendedLifetime(windows) {}
        let sorted = times.sorted()
        print("DRAWN \(piece.debugDescription): half in \(sorted[20]) ms, the slowest in \(sorted[39]) ms")
        // It takes about 25 ms on an M-series Mac. The limit is for slow and busy ones: without the cuts it takes seconds.
        #expect(sorted[30] < 200)
    }

    private func settle(_ view: NSView) {
        view.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
    }

    @Test func everyWindowDrawsInLightAndDark() throws {
        // For people who want to look at them.
        let wanted = ProcessInfo.processInfo.environment["MAXIMUS_PICTURES"].map { URL(fileURLWithPath: $0).appendingPathComponent("app") }
        let folder = wanted ?? FileManager.default.temporaryDirectory.appendingPathComponent("maximus-\(UUID().uuidString)")
        defer { if wanted == nil { try? FileManager.default.removeItem(at: folder) } }
        let names = Snapshots(folder: folder).renderAll()
        let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        // Each file is called "07-bar-idle.png".
        let drawn = files.map { String($0.deletingPathExtension().lastPathComponent.drop { $0 != "-" }.dropFirst()) }
        let missing = Set(names).subtracting(drawn)
        #expect(missing.isEmpty, "every state could be drawn")
        #expect(files.count == names.count && Set(names).count == names.count, "every state has a name of its own")
        // A new state needs no change here. Fewer means that one fell out of the list.
        #expect(names.count >= 142)
        let different = try Set(files.map { try Data(contentsOf: $0) })
        #expect(different.count == files.count, "every state looks different")
    }

    @Test func everyDrawingKeepsItsXInside() throws {
        let area = CGSize(width: 800, height: 600)
        for (x, y) in [(0, 0), (1000, 1000), (0, 1000), (500, 500)] {
            for kind in ["note", "circle", "highlight", "point"] {
                let action = try Action([
                    "epoch": 1, "task": "t", "rev": 1, "id": "d", "frame": 1, "kind": .string(kind),
                    "x": .number(Double(x)), "y": .number(Double(y)), "text": "A longer note near the edge",
                ])
                let corner = DrawingShape(Drawing(action: action), in: area).corner
                #expect(CGRect(x: 10, y: 10, width: 780, height: 580).insetBy(dx: -0.1, dy: -0.1).contains(corner), "\(kind) at \(x), \(y)")
            }
        }
    }

    private func key(_ code: CGKeyCode, _ flags: CGEventFlags) throws -> NSEvent {
        let event = try #require(CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true))
        event.flags = flags
        return try #require(NSEvent(cgEvent: event))
    }

    /// The bar's window is made and moved here, but never put on the screen.
    @Test func theBarSettlesInItsThreePlacesAndMovesWithTheArrows() throws {
        let model = model()
        let bar = BarWindow(model: model)
        bar.fit()
        let area = try #require((bar.panel.screen ?? NSScreen.main)?.visibleFrame)
        for corner in BarCorner.allCases {
            model.change { $0.corner = corner }
            bar.settle()
            let frame = bar.panel.frame
            #expect(abs(frame.maxY - area.maxY) < 1, "at the top")
            let wanted = corner == .left ? area.minX + 4 : corner == .right ? area.maxX - frame.width - 4 : area.midX - frame.width / 2
            #expect(abs(frame.minX - wanted) < 1, "\(corner)")
        }
        model.change { $0.corner = .centre }
        #expect(bar.panel.performKeyEquivalent(with: try key(123, [.maskControl, .maskAlternate])))
        #expect(model.settings.corner == .left)
        #expect(bar.panel.performKeyEquivalent(with: try key(124, [.maskControl, .maskAlternate])))
        #expect(model.settings.corner == .centre)
        #expect(!bar.panel.isVisible)
    }

    @Test func aRequestTypedInTheBarIsSentOnceAndTheFieldEmptied() {
        let (model, demo) = story()
        model.fieldText = "turn this into a bar chart please"
        model.submitField()
        #expect(model.fieldText.isEmpty && demo.server.chapter?.id == "chart")
        model.submitField()
        for _ in 0..<1500 { clock.advance(by: 20) }
        #expect(demo.world.chart == .bar)
    }

    @Test func theComputerIsStartedOnceAndToldOfHiddenApps() {
        let clock = clock
        var (started, ended) = (0, 0)
        var hidden: [Set<String>] = []
        let model = AppModel(store: MemorySettings(), permissions: FakePermissions(), clock: clock) { _ in
            LiveComputer(
                session: Demo(clock: clock).session, tryOut: NothingToTry(), start: { started += 1 }, end: { ended += 1 },
                hide: { hidden.append($0) })
        }
        #expect(started == 1 && ended == 0, "nobody has to turn it on")
        model.change { $0.hiddenApps = ["com.example.bank"] }
        model.change { $0.corner = .left }
        #expect(hidden == [["com.example.bank"]], "told at once, and only when it changed")
        model.quit()
        #expect(ended == 1)
    }

    @Test func everyBarButtonDoesItsPart() throws {
        let (model, demo) = story()
        var opened = 0
        model.onOpenSettings = { opened += 1 }
        model.press(.settings)
        model.press(.talk)
        #expect(opened == 1 && model.session.microphone == .on)
        model.press(.mute)
        #expect(model.session.microphone == .off)
        model.isMinimised = true
        model.press(.review)
        #expect(!model.isMinimised && model.reviewRequests == 1)
        demo.server.play(try #require(Story.chapters.first { $0.id == "takeover" }))
        for _ in 0..<3000 where model.session.bar != .paused { clock.advance(by: 20) }
        model.press(.resume)
        #expect(model.session.bar == .working)
        demo.server.onEvent?(.connection(up: false))
        #expect(model.session.bar == .offline)
        model.press(.retry)
        #expect(model.session.bar != .offline)
    }

    /// The offer has a place of its own there, and a Mac that cannot do it shows nothing.
    @Test func settingsOfferTheDownloadOnlyWhereItWorks() {
        func height(_ state: HearingFilesState?) -> CGFloat {
            let host = NSHostingView(rootView: HearingSection(files: state.map(FakeHearingFiles.init), here: .later).frame(width: 500))
            host.layoutSubtreeIfNeeded()
            return host.fittingSize.height
        }
        #expect(height(nil) == 0 && height(.impossible) == 0)
        for state in Snapshots.hearing.map(\.state) { #expect(height(state) > 0) }
    }

    /// Every size of text, a chosen server, hidden apps and a problem, drawn without a window on the screen.
    @Test func settingsDrawWhateverIsChosen() throws {
        func size(_ settings: AppSettings, problem: Bool = false) -> NSSize {
            let model = model(settings)
            model.onShortcut = { _ in !problem }
            model.useShortcut()
            let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
            window.isReleasedWhenClosed = false
            let host = NSHostingView(rootView: VStack { SettingsView(model: model); DestinationPicker(model: model); BarRoot(model: model) })
            window.contentView = host
            settle(host)
            return host.fittingSize
        }
        var chosen = AppSettings()
        chosen.destination = .server(address: "my-server.local")
        chosen.hiddenApps = ["com.example.bank"]
        #expect(size(chosen, problem: true).height > size(AppSettings()).height, "the address has a field of its own")
        for destination in [Destination.semafore, .thisMac] {
            chosen.destination = destination
            #expect(size(chosen).height > 0)
        }
        chosen.textSize = .larger
        #expect(size(chosen).width > 0)
    }
}
