import AppKit
import MaximusKit
import Testing

@testable import MaximusSystem
@testable import MaximusUI

/// The marks on a real display, with the real Accessibility and the window of another program. It shows windows, so it runs only
/// on GitHub, whose Macs nobody uses, and alone, because it takes the time. It presses nothing.
@MainActor @Suite(.serialized, .enabled(if: ProcessInfo.processInfo.environment["GITHUB_ACTIONS"] == "true" && ProcessInfo.processInfo.environment["MAXIMUS_REAL_MARKS"] == "1")) struct RealMarkTests {
    static func isNear(_ one: CGRect?, _ other: CGRect?) -> Bool {
        guard let one, let other else { return false }
        return one.isNearly(other, within: 2)
    }

    @Test func marksFollowARealWindow() async throws {
        guard AXIsProcessTrusted() else {
            print("REAL MARKS: this Mac does not let the test use Accessibility")
            return
        }
        NSApplication.shared.setActivationPolicy(.accessory)
        let other = try OtherApp("window")
        defer { other.end() }
        _ = try await other.hear("ready")
        try await Task.sleep(for: .seconds(1))
        let rig = RealRig()
        defer { rig.panel.orderOut(nil) }

        // The estimate lies beside the control each time, and often on its neighbour.
        var times: [Double] = [], hits = 0, seen = 0
        let places = try await other.places()
        #expect(places.count >= 12)
        for (index, name) in places.keys.sorted().enumerated() {
            let place = try #require(places[name])
            let aside = [CGVector(dx: 60, dy: 0), CGVector(dx: 0, dy: 26), CGVector(dx: -30, dy: -20), CGVector(dx: 5, dy: 3)][index % 4]
            times.append(try await rig.mark(name, at: CGPoint(x: place.midX + aside.dx, y: place.midY + aside.dy)))
            #expect(Self.isNear(rig.frame, place), "\(name): \(String(describing: rig.frame)) for \(place)")
            if Self.isNear(rig.frame, place) { hits += 1 }
            if index < 8, let picture = try await rig.screenshot(), let ring = picture.ring(around: place.middle), ring.insetBy(dx: -1, dy: -1).contains(place) {
                seen += 1
            }
        }
        let sorted = times.sorted()
        print(String(format: "REAL MARKS: %d of %d on the control, the screenshot shows %d of 8, %.0f ms in the middle and %.0f at most", hits, places.count, seen, sorted[sorted.count / 2], sorted[sorted.count - 1]))

        try await moves(rig, other)
    }

    private func moves(_ rig: RealRig, _ other: OtherApp) async throws {
        var place = try #require(try await other.places()["Letter 3"])
        _ = try await rig.mark("Letter 3", at: place.middle)
        var began = ContinuousClock.now
        other.tell("move 90 40")
        place = place.offsetBy(dx: 90, dy: 40)
        #expect(try await rig.wait { Self.isNear(rig.frame, place) }, "it moves with the window")
        print("REAL MARKS: at its new place \((ContinuousClock.now - began) / .milliseconds(1)) ms after the window moved")

        other.tell("scroll 30")
        #expect(try await rig.wait { Self.isNear(rig.frame, place.offsetBy(dx: 0, dy: -30)) }, "it moves with the list")
        other.tell("scroll 400")
        #expect(try await rig.wait { rig.session.drawings.first?.isVisible == false }, "it hides when it is scrolled away")
        other.tell("scroll 0")
        #expect(try await rig.wait { rig.session.drawings.first?.isVisible == true && Self.isNear(rig.frame, place) })

        other.tell("full")
        try await Task.sleep(for: .seconds(3))
        let full = try #require(try await other.places()["Save"])
        let took = try await rig.mark("Save", at: CGPoint(x: full.midX + 60, y: full.midY))
        #expect(Self.isNear(rig.frame, full), "in a full-screen app: \(String(describing: rig.frame)) for \(full)")
        let ring = try await rig.screenshot()?.ring(around: full.middle)
        print("REAL MARKS: full screen after \(took) ms, the screenshot shows it: \(ring?.insetBy(dx: -1, dy: -1).contains(full) ?? false)")
        other.tell("full")
        try await Task.sleep(for: .seconds(3))

        began = ContinuousClock.now
        other.tell("close")
        #expect(try await rig.wait { !rig.session.drawings.contains(where: \.isVisible) }, "nothing is left of a closed window")
        print("REAL MARKS: gone \((ContinuousClock.now - began) / .milliseconds(1)) ms after the window closed")
    }
}
