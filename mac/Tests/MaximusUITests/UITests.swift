import AppKit
import MaximusDemo
import MaximusKit
import MaximusStandIn
import SwiftUI
import Testing

@testable import MaximusUI

/// None of these show a window, and no event is ever posted: they are handed to the window directly.
@MainActor @Suite(.serialized) struct UITests {
    let clock = ManualClock()

    private func model(
        _ settings: AppSettings = AppSettings(), store: MemorySettings? = nil, obstacle: String? = "Practice only"
    ) -> AppModel {
        AppModel(
            store: store ?? MemorySettings(settings), permissions: FakePermissions(), clock: clock, liveObstacle: obstacle
        ) { _ in throw CocoaError(.featureUnsupported) }
    }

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
        func connect() { onEvent?(.connection(up: true)) }
        func send(track: String, payload: JSONValue) { sent.append((track, payload)) }
        func send(_ frame: CapturedFrame) {}
        func send(samples: [Float]) {}
    }

    private final class FailingCore: Core {
        let inner = StandInCore()
        var hasFailed = false
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            hasFailed ? #"[{"effect":"bar","state":"failed","text":""}]"# : inner.handle(eventJSON, nowMs: nowMs)
        }
    }

    /// The "computer" in here is the practice one, so nothing real is reached.
    @Test func restartMakesANewCoreAndConnectionAndPassesNothingOn() throws {
        var cores: [FailingCore] = []
        var links: [SilentLink] = []
        var ended = 0
        let model = AppModel(
            store: MemorySettings(), permissions: FakePermissions(), clock: clock, liveObstacle: nil
        ) { [clock] _ in
            cores.append(FailingCore())
            links.append(SilentLink())
            let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
            let session = Session(
                core: cores.last!, screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer,
                link: links.last!, clock: clock, destination: "test")
            return LiveComputer(session: session, tryOut: NothingToTry(), start: {}, end: { ended += 1 })
        }
        model.useThisComputer(true)
        links[0].onEvent?(.ready(["v": 1, "epoch": 0, "resume": "old-token"]))
        model.press(.restart)
        #expect(cores.count == 1, "a working core is never replaced")
        cores[0].hasFailed = true
        model.session.escape()
        #expect(model.session.bar == .failed)
        let old = model.session
        model.press(.restart)
        #expect(cores.count == 2 && ended == 1 && model.session !== old && !model.session.hasFailed)
        #expect(links[0].onEvent == nil, "the old connection reaches nothing")
        #expect(links[1].sent.first { $0.track == "maximus.hello" } != nil)
        #expect(!links[1].sent.contains { $0.payload.text.contains("old-token") })
    }

    /// Lays the card out in a window that is never shown.
    private func card(lines: Int, onEnd: @escaping () -> Void) -> NSWindow {
        let text = (1...lines).map { "Line \($0)" }.joined(separator: "\n")
        var card = ApprovalCard(approval: Approval(id: "a", digest: "d", summary: "Send?", details: [Detail("Message", text)])) { _ in }
        card.onEnd = onEnd
        let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        let host = NSHostingView(rootView: card.frame(width: 400))
        window.contentView = host
        host.setFrameSize(host.fittingSize)
        settle(host)
        return window
    }

    private func settle(_ view: NSView) {
        view.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
    }

    private func scroller(in view: NSView) -> NSScrollView? {
        (view as? NSScrollView) ?? view.subviews.lazy.compactMap { self.scroller(in: $0) }.first
    }

    @Test func aShortMessageCanBeApprovedAtOnce() {
        var seen = false
        _ = card(lines: 3) { seen = true }
        #expect(seen)
    }

    @Test func aLongMessageHasToBeSeenToItsEnd() throws {
        var seen = false
        let window = card(lines: 200) { seen = true }
        #expect(!seen, "most of it is still out of sight")
        let host = try #require(window.contentView)
        let scroll = try #require(scroller(in: host))
        let page = try #require(scroll.documentView)
        #expect(page.frame.height > scroll.contentView.bounds.height * 2)
        scroll.contentView.scroll(to: NSPoint(x: 0, y: page.frame.height - scroll.contentView.bounds.height))
        scroll.reflectScrolledClipView(scroll.contentView)
        settle(host)
        #expect(seen)
    }

    @Test func aDemoRunNeverTakesTheKeyboard() {
        let panel = OwnPanel(content: Text("Demo"))
        panel.neverTakesKeyboard = true
        #expect(!panel.canBecomeKey)
        let window = WatchOnlyWindow(contentViewController: NSHostingController(rootView: Text("Practice")))
        #expect(!window.canBecomeKey && !window.canBecomeMain)
    }

    @Test func minimisingKeepsTheTaskGoing() throws {
        let model = model()
        model.demo?.server.play(try #require(Story.chapters.first))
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
        let model = model()
        model.demo?.server.play(try #require(Story.chapters.first))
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

    @Test func theRealComputerIsRefusedWithoutTheSafetyCore() {
        var settings = AppSettings()
        settings.useThisComputer = true
        let store = MemorySettings(settings)
        let model = model(store: store, obstacle: "No safety core")
        #expect(model.live == nil && model.demo != nil)
        #expect(model.problem == "No safety core")
        #expect(!store.load().useThisComputer)
    }

    @Test func aFailedStartFallsBackToPractice() {
        let model = model(obstacle: nil)
        model.useThisComputer(true)
        #expect(model.live == nil && model.demo != nil && model.problem != nil)
        #expect(!model.settings.useThisComputer)
    }

    @Test func aTakenShortcutIsSaid() {
        let model = model()
        model.onShortcut = { _ in false }
        model.change { $0.shortcut = Shortcut.choices.last ?? $0.shortcut }
        #expect(model.problem?.contains("Another app") == true)
    }

    @Test(arguments: SetupStep.allCases) func everySetupStepCanBeSkipped(_ step: SetupStep) {
        for state in [PermissionState.allowed, .notYet, .refused] {
            #expect(!step.nextWords(destination: .notChosen, state: state).isEmpty)
        }
        if step.permission != nil { #expect(step.nextWords(destination: .notChosen, state: .refused) == "Skip for now") }
    }

    @Test func everyWindowDrawsInLightAndDark() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("maximus-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        Snapshots(folder: folder).renderAll()
        let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        #expect(files.count == 2 * (Snapshots.moments.count + 1 + SetupStep.allCases.count + 1))
    }

    @Test func everyDrawingKeepsItsXInside() throws {
        let area = CGSize(width: 800, height: 600)
        for (x, y) in [(0, 0), (1000, 1000), (0, 1000), (500, 500)] {
            for kind in ["note", "circle", "highlight", "point"] {
                let action = try Action([
                    "epoch": 1, "task": "t", "rev": 1, "id": "d", "frame": 1, "kind": .string(kind),
                    "x": .number(Double(x)), "y": .number(Double(y)), "text": "A longer note near the edge",
                ])
                let corner = DrawingShape(action, in: area).corner
                #expect(CGRect(x: 10, y: 10, width: 780, height: 580).insetBy(dx: -0.1, dy: -0.1).contains(corner), "\(kind) at \(x), \(y)")
            }
        }
    }
}
