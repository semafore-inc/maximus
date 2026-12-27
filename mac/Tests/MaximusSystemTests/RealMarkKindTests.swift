import AppKit
import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// Things of all kinds in a real window, once with the parts of macOS and once as a page.
extension RealMarkTests {
    private struct Thing {
        let kind: String, name: String, frame: CGRect
    }

    private struct Count {
        var all = 0, estimates = 0, hits = 0
    }

    private static func things(_ other: OtherApp) async throws -> [Thing] {
        other.tell("where")
        return try await other.hear("end").compactMap { line in
            let parts = line.split(separator: "|").map(String.init), n = parts.dropFirst(2).compactMap(Double.init)
            return n.count == 4 ? Thing(kind: parts[0], name: parts[1], frame: CGRect(x: n[0], y: n[1], width: n[2], height: n[3])) : nil
        }
    }

    /// Around this one, and around nothing much larger or smaller.
    private static func fits(_ mark: CGRect?, _ thing: Thing) -> Bool {
        guard let mark, thing.frame.insetBy(dx: -2, dy: -2).contains(mark.middle) else { return false }
        let both = mark.intersection(thing.frame).area
        return both >= 0.6 * (mark.area + thing.frame.area - both)
    }

    /// What macOS says is at a point, for a look at what went wrong.
    private static func chain(at point: CGPoint) -> String {
        var next = Element.at(point), words: [String] = []
        while let one = next, words.count < 6 {
            words.append("\(one.role) \(one.label.prefix(20)) \((try? one.frame()).flatMap { $0 }.map { "\(Int($0.minX)) \(Int($0.minY)) \(Int($0.width)) \(Int($0.height))" } ?? "-")")
            next = one.element(kAXParentAttribute)
        }
        return words.joined(separator: " < ")
    }

    /// How far recorded answers of models were from the middle of what was meant, in thousandths of the picture. The names of
    /// these things were never shown to a model, so the names are certain here and only the places are off.
    private static func misses() throws -> [CGVector] {
        let recorded = try MarkHitTests.Recorded()
        return recorded.answers.compactMap { answer in
            recorded.screens[answer.screen].first { $0.name == answer.name }.map { CGVector(dx: answer.point.x - $0.frame.midX, dy: answer.point.y - $0.frame.midY) }
        }
    }

    @Test(arguments: ["native", "web"]) func marksFitThingsOfAllKinds(_ way: String) async throws {
        guard AXIsProcessTrusted() else {
            print("REAL THINGS: this Mac does not let the test use Accessibility")
            return
        }
        NSApplication.shared.setActivationPolicy(.accessory)
        let other = try OtherApp("things")
        defer { other.end() }
        _ = try await other.hear("ready")
        other.tell(way)
        try await Task.sleep(for: .seconds(2))
        let rig = RealRig()
        defer { rig.panel.orderOut(nil) }
        // A page tells about itself only after somebody has asked.
        _ = try await rig.mark("Save", at: CGPoint(x: rig.area.midX, y: rig.area.midY))
        try await Task.sleep(for: .seconds(2))

        let things = try await Self.things(other), misses = try Self.misses()
        for (title, factor) in [("as models miss", 1.0), ("missed by 25 thousandths more", 0.0)] {
            var counts: [String: Count] = [:], times: [Double] = [], wild = 0
            for (index, thing) in things.enumerated() where thing.kind != "away" {
                let miss = misses[index * 7 % misses.count], turn = Double(index) * 2.4
                let more = factor == 0 ? CGVector(dx: 25 * cos(turn), dy: 25 * sin(turn)) : .zero
                let point = CGPoint(
                    x: thing.frame.midX + (miss.dx + more.dx) / 1000 * rig.area.width, y: thing.frame.midY + (miss.dy + more.dy) / 1000 * rig.area.height)
                times.append(try await rig.mark(thing.name, at: point, width: thing.kind == "row" ? thing.frame.width : nil))
                var count = counts[thing.kind] ?? Count()
                count.all += 1
                if thing.frame.contains(point) { count.estimates += 1 }
                if hypot(miss.dx, miss.dy) > MarkSearch.reachWhole { wild += 1 }
                if Self.fits(rig.frame, thing) {
                    count.hits += 1
                } else {
                    let place = String(describing: rig.session.drawings.first?.place), off = Int(hypot(miss.dx, miss.dy))
                    print("REAL THINGS: \(way), \(title), no: \(thing.kind) \(thing.name) at \(thing.frame), off by \(off), \(place); there: \(Self.chain(at: thing.frame.middle))")
                }
                counts[thing.kind] = count
            }
            for (kind, count) in counts.sorted(by: { $0.key < $1.key }) {
                print("REAL THINGS: \(way), \(title), \(kind): estimate on it \(count.estimates) of \(count.all), mark around it \(count.hits)")
            }
            // One recorded place in 260 lies almost half of the screen away.
            let missing = counts.values.reduce(0) { $0 + $1.all - $1.hits }
            print("REAL THINGS: \(way), \(title), \(missing) missing, \(wild) estimates far away")
            #expect(missing <= wild)
            let sorted = times.sorted()
            print(String(format: "REAL THINGS: %@, %.0f ms in the middle and %.0f at most", "\(way), \(title)", sorted[sorted.count / 2], sorted[sorted.count - 1]))
        }
        try await scrolled(way, things, rig, other)
    }

    /// First what lies out of sight, then the same after the list or the page was scrolled.
    private func scrolled(_ way: String, _ things: [Thing], _ rig: RealRig, _ other: OtherApp) async throws {
        let away = things.filter { $0.kind == "away" }
        #expect(!away.isEmpty)
        var arrows = 0, found = 0, fresh = 0
        for thing in away {
            other.tell("scroll 0")
            try await Task.sleep(for: .milliseconds(500))
            let time = try await rig.mark(thing.name, at: CGPoint(x: rig.area.midX - 200, y: rig.area.midY + 100))
            print(String(format: "REAL THINGS: %@, the way to %@ after %.0f ms", way, thing.name, time))
            if case .away(_, .down) = rig.session.drawings.first?.place { arrows += 1 } else { print("REAL THINGS: \(way), no arrow: \(thing.name) \(String(describing: rig.session.drawings.first?.place))") }
            let row = Int(thing.name.split(separator: " ").last ?? "").map { $0 - 1 }
            other.tell("scroll \(row ?? Int(thing.frame.midY - rig.area.midY))")
            try await Task.sleep(for: .milliseconds(700))
            guard let now = try await Self.things(other).first(where: { $0.name == thing.name && ["cell", "heading"].contains($0.kind) }) else {
                print("REAL THINGS: \(way), did not scroll to \(thing.name)")
                continue
            }
            if Self.fits(rig.frame, now) { found += 1 } else { print("REAL THINGS: \(way), after scrolling: \(now) mark \(String(describing: rig.frame))") }
            _ = try await rig.mark(thing.name, at: CGPoint(x: now.frame.midX + 8, y: now.frame.midY + 6))
            if Self.fits(rig.frame, now) { fresh += 1 }
        }
        print("REAL THINGS: \(way), out of sight: an arrow for \(arrows) of \(away.count), on it after scrolling \(found), marked only after scrolling \(fresh)")
        #expect(arrows == away.count && found == away.count && fresh == away.count)
    }
}
