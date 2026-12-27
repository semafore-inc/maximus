import AppKit
import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// What marks do beside other things on a real display: an open menu, and a step that reads the same app.
extension RealMarkTests {
    private func things() async throws -> OtherApp {
        NSApplication.shared.setActivationPolicy(.accessory)
        let other = try OtherApp("things")
        _ = try await other.hear("ready")
        other.tell("native")
        try await Task.sleep(for: .seconds(2))
        return other
    }

    @Test func aMarkInAnOpenMenuCanBeSeen() async throws {
        guard AXIsProcessTrusted() else { return print("REAL MENU: this Mac does not let the test use Accessibility") }
        let other = try await things(), rig = RealRig()
        defer {
            other.end()
            rig.panel.orderOut(nil)
        }
        other.tell("menu")
        let corner = try await other.hear("end").last?.split(separator: "|").compactMap { Double($0) } ?? []
        try #require(corner.count == 2)
        try await Task.sleep(for: .seconds(1))
        let menus = (Pane.onScreen() ?? []).filter { $0.layer == Pane.menuLayer }
        #expect(!menus.isEmpty, "or this proves nothing")
        for (index, name) in ["Rename", "Duplicate", "Archive"].enumerated() {
            let took = try await rig.mark(name, at: CGPoint(x: corner[0] + 50, y: corner[1] + 16 + 22 * Double(index)))
            let item = try #require(rig.frame, "\(name): \(String(describing: rig.session.drawings.first?.place))")
            #expect(menus.contains { $0.frame.insetBy(dx: -2, dy: -2).contains(item) })
            let ring = try await rig.screenshot()?.ring(around: item.middle)
            let isSeen = ring.map { $0.insetBy(dx: -2, dy: -2).contains(item.insetBy(dx: 2, dy: 2)) } ?? false
            print("REAL MENU: \(name) after \(Int(took)) ms, the screenshot shows it: \(isSeen)")
            #expect(isSeen, "\(String(describing: ring)) around \(item)")
        }
        other.tell("unmenu")
    }

    private enum Beside: String, CaseIterable { case nothing = "alone", look = "beside a look", waiting = "beside a look that gives way" }

    /// The step's own look at a button of a small window, while the look for a mark goes through a large one of the same app. The
    /// marks have names that nothing there has, so that each look goes through all of it.
    @Test func aStepIsNotSlowedDownByALook() async throws {
        guard AXIsProcessTrusted() else { return print("REAL STEP: this Mac does not let the test use Accessibility") }
        let other = try await things(), rig = RealRig(), area = rig.area
        defer {
            other.end()
            rig.panel.orderOut(nil)
        }
        let reader = AccessibilityReader(hidden: HiddenApps([]), finder: .real(isOwnKeyboard: { false })) { _ in area }
        other.tell("where")
        let places = try await other.hear("end")
        let (save, oslo) = (try #require(Self.middle("button|Save|", places)), try #require(Self.middle("row|Oslo|", places)))
        let large = ContinuousClock.now, reading = reader.readNow(save, end: nil)
        print("REAL STEP: all of the large window, \(Int((ContinuousClock.now - large) / .milliseconds(1))) ms, complete: \(!reading.isIncomplete)")
        other.tell("note")
        let corner = try await other.hear("end").last?.split(separator: "|").compactMap { Double($0) } ?? []
        try #require(corner.count == 2)
        let reply = CGPoint(x: corner[0], y: corner[1])
        try await Task.sleep(for: .seconds(1))
        try #require(reader.readNow(reply, end: nil).at.label == "Reply")
        for (use, name) in [(AccessibilityReader.WindowUse.ifLikely, "look with its window"), (.never, "last look before a click")] {
            var middles: [Beside: Double] = [:]
            for beside in Beside.allCases {
                let times = try await Self.times(beside, rig, at: oslo) { _ = reader.readNow(reply, end: nil, window: use) }
                try #require(times.count >= 20, "\(name), \(beside.rawValue): only \(times.count) times")
                let (middle, most) = (times[times.count / 2], times[times.count - 1])
                middles[beside] = middle
                print(String(format: "REAL STEP: %@, %@, %d times, %.1f ms in the middle, %.1f for nine of ten, %.1f at most", name, beside.rawValue, times.count, middle, times[times.count * 9 / 10], most))
            }
            let alone = try #require(middles[.nothing]), beside = try #require(middles[.look]), waiting = try #require(middles[.waiting])
            // A question that the app answers already cannot be called back. That took about 10 ms on GitHub.
            #expect(waiting <= max(alone * 1.5 + 5, alone + (beside - alone) * 0.4), "most of the delay must be gone")
        }
    }

    private static func middle(_ start: String, _ places: [String]) -> CGPoint? {
        guard let n = places.first(where: { $0.hasPrefix(start) })?.split(separator: "|").compactMap({ Double($0) }), n.count == 4 else { return nil }
        return CGPoint(x: n[0] + n[2] / 2, y: n[1] + n[3] / 2)
    }

    /// Sorted, in milliseconds. Only those that began during a look count.
    private static func times(_ beside: Beside, _ rig: RealRig, at point: CGPoint, _ step: @escaping @Sendable () -> Void) async throws -> [Double] {
        rig.session.clearDrawings()
        let end = ContinuousClock.now + .seconds(40)
        var times: [Double] = [], turn = 0
        while times.count < 60, ContinuousClock.now < end {
            turn += 1
            if beside != .nothing, !rig.isLooking {
                rig.draw("Nowhere \(turn)", at: point)
                try await Task.sleep(for: .milliseconds(20))
            }
            let counts = beside == .nothing || rig.isLooking
            if beside == .waiting { rig.finder.hold(true) }
            let time = await time(step)
            if beside == .waiting { rig.finder.hold(false) }
            if counts { times.append(time) }
            try await Task.sleep(for: .milliseconds(10))
        }
        return times.sorted()
    }

    private static func time(_ work: @escaping @Sendable () -> Void) async -> Double {
        await withCheckedContinuation { done in
            DispatchQueue(label: "maximus.test.step", qos: .userInteractive).async {
                let began = ContinuousClock.now
                work()
                done.resume(returning: (ContinuousClock.now - began) / .milliseconds(1))
            }
        }
    }
}
