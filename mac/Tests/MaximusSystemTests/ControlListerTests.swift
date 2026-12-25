import ApplicationServices
import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusSystem

/// The part that reads on a thread of its own, with a made-up screen.
@MainActor struct ControlListerTests {
    private let world = MadeUpScreen()
    private let clock = ManualClock()

    init() {
        world.window(10, CGRect(x: 0, y: 100, width: 500, height: 500), [
            MadeUpScreen.part("AXButton", CGRect(x: 10, y: 110, width: 80, height: 20), name: "Send")
        ])
    }

    private func lister(_ hidden: HiddenApps = HiddenApps([])) -> ControlLister {
        ControlLister(hidden: hidden, screen: world.screen, clock: clock) { $0 == 1 ? MadeUpScreen.area : nil }
    }
    private func read(_ lister: ControlLister, display: Int = 1, meanwhile: () -> Void = {}) async -> ControlReadingEnd {
        await withCheckedContinuation { done in
            lister.list(display: display) { done.resume(returning: $0) }
            meanwhile()
        }
    }

    @Test func itReadsAwayFromTheMainThread() async {
        var ends: [ControlReadingEnd] = []
        nonisolated(unsafe) var wasMain = false
        world.onPanes = { wasMain = wasMain || Thread.isMainThread }
        let lister = lister()
        lister.onEnd = { ends.append($0) }
        let end = await read(lister)
        let send = ListedControl(label: "Send", role: "button", point: ScreenPoint(x: 50, y: 120))
        #expect(end == .whole(ControlList([send], began: clock.nowMs, ended: clock.nowMs)) && ends == [end])
        #expect(!wasMain)
        #expect(await read(lister, display: 2) == .none(.silent))
        world.isTypingPassword = true
        #expect(await read(lister) == .none(.password))
    }

    @Test func aListFromBeforeAnAppWasHiddenIsThrownAway() async {
        let hidden = HiddenApps([])
        let lister = lister(hidden)
        #expect(await read(lister, meanwhile: { hidden.replace(["com.example.other"]) }) == .none(.stopped))
        guard case .whole = await read(lister) else { return #expect(Bool(false), "the next one counts") }
    }

    @Test func aStepNeedNotWaitForIt() async {
        let gate = DispatchSemaphore(value: 0)
        world.onPanes = { gate.wait() }
        let lister = lister()
        let end = await read(lister) {
            lister.stop()
            gate.signal()
            gate.signal()
        }
        #expect(end == .none(.stopped))
        world.onPanes = nil
        guard case .whole = await read(lister) else { return #expect(Bool(false), "a stop ends only the one under way") }
    }

    @Test func whatMacOSSaysAboutAWindowIsUnderstood() {
        let bounds = CGRect(x: 1, y: 2, width: 30, height: 40).dictionaryRepresentation
        var info: [String: Any] = [
            kCGWindowOwnerPID as String: pid_t(7), kCGWindowBounds as String: bounds, kCGWindowNumber as String: 5, kCGWindowLayer as String: 24,
            kCGWindowOwnerName as String: "Window Server",
        ]
        let pane = Pane(info) { "app \($0)" }
        #expect(pane == Pane(number: 5, process: 7, bundle: "app 7", frame: CGRect(x: 1, y: 2, width: 30, height: 40), layer: 24, isSystem: true))
        #expect(pane?.isMenuBar == true && pane?.isBackground == false && pane?.isDock == false)
        info[kCGWindowLayer as String] = nil
        #expect(Pane(info) { _ in nil } == nil)
    }

    /// Places come from macOS in a box of their own.
    @Test func placesAreUnboxed() throws {
        var (point, size) = (CGPoint(x: 3, y: 4), CGSize(width: 5, height: 6))
        let boxes = [try #require(AXValueCreate(.cgPoint, &point)), try #require(AXValueCreate(.cgSize, &size))]
        #expect(RealNode.readable(boxes[0]) as? CGPoint == point && RealNode.readable(boxes[1]) as? CGSize == size)
        let known = KnownNode(node: FakeNode("AXButton"), known: KnownNode.answers([kAXPositionAttribute, kAXSizeAttribute], boxes))
        #expect(try Element(known).frame() == CGRect(origin: point, size: size))
    }
}
