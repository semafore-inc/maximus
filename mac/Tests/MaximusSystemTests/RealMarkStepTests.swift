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

    /// The step's own look at a button, which also reads the window. The marks have names that nothing in the window has, so that
    /// each look goes through the whole window.
    @Test func aStepIsNotSlowedDownByALook() async throws {
        guard AXIsProcessTrusted() else { return print("REAL STEP: this Mac does not let the test use Accessibility") }
        let other = try await things(), rig = RealRig(), area = rig.area
        defer {
            other.end()
            rig.panel.orderOut(nil)
        }
        let reader = AccessibilityReader(hidden: HiddenApps([]), finder: .real(isOwnKeyboard: { false })) { _ in area }
        other.tell("where")
        let line = try #require(try await other.hear("end").first { $0.hasPrefix("button|Save|") })
        let place = line.split(separator: "|").compactMap { Double($0) }
        let save = CGPoint(x: place[0] + place[2] / 2, y: place[1] + place[3] / 2)
        #expect(reader.readNow(save, end: nil).at.label == "Save")
        var middles: [Beside: Double] = [:]
        for beside in Beside.allCases {
            var times: [Double] = []
            for turn in 0..<400 where times.count < 60 {
                if beside != .nothing, !rig.isLooking {
                    rig.draw("Nowhere \(turn)", at: CGPoint(x: area.midX, y: area.midY))
                    try await Task.sleep(for: .milliseconds(20))
                }
                let wasLooking = rig.isLooking
                if beside == .waiting { rig.finder.hold(true) }
                let time = await Self.time { _ = reader.readNow(save, end: nil) }
                if beside == .waiting { rig.finder.hold(false) }
                if beside == .nothing || wasLooking && rig.isLooking { times.append(time) }
                try await Task.sleep(for: .milliseconds(10))
            }
            let sorted = times.sorted()
            try #require(sorted.count >= 20, "\(beside.rawValue): only \(sorted.count) times")
            middles[beside] = sorted[sorted.count / 2]
            print(String(format: "REAL STEP: %@, %d times, %.1f ms in the middle, %.1f for nine of ten, %.1f at most", beside.rawValue, sorted.count, sorted[sorted.count / 2], sorted[sorted.count * 9 / 10], sorted[sorted.count - 1]))
        }
        let alone = try #require(middles[.nothing]), waiting = try #require(middles[.waiting])
        #expect(waiting <= alone * 1.5 + 5)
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
