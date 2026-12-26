import AppKit
import MaximusDemo
import MaximusKit
import MaximusRustCore
import SwiftUI
import Testing

@testable import MaximusSystem
@testable import MaximusUI

/// Another program with a made-up window, which says itself where its controls are.
@MainActor private final class OtherApp {
    private let process = Process(), input = Pipe(), output = Pipe(), folder: URL
    private var lines: [String] = []

    init() throws {
        folder = FileManager.default.temporaryDirectory.appending(path: "maximus-window-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let source = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../scripts/tests/small/window.swift").standardizedFileURL
        let program = folder.appending(path: "window")
        let build = Process()
        build.executableURL = URL(filePath: "/usr/bin/xcrun")
        build.arguments = ["swiftc", "-parse-as-library", "-suppress-warnings", "-o", program.path, source.path]
        try build.run()
        build.waitUntilExit()
        guard build.terminationStatus == 0 else { throw NoAnswer() }
        process.executableURL = program
        (process.standardInput, process.standardOutput) = (input, output)
        output.fileHandleForReading.readabilityHandler = { [weak self] file in
            let new = String(decoding: file.availableData, as: UTF8.self).split(separator: "\n").map(String.init)
            Task { @MainActor in self?.lines += new }
        }
        try process.run()
    }

    func tell(_ words: String) { input.fileHandleForWriting.write(Data((words + "\n").utf8)) }

    func hear(_ word: String) async throws -> [String] {
        for _ in 0..<1000 {
            if let end = lines.firstIndex(of: word) {
                defer { lines.removeFirst(end + 1) }
                return Array(lines[..<end])
            }
            try await Task.sleep(for: .milliseconds(10))
        }
        throw NoAnswer()
    }

    /// What shows of its controls, in points of the display.
    func places() async throws -> [String: CGRect] {
        tell("where")
        let all = try await hear("end").map { $0.split(separator: " ").map(String.init) }
        return Dictionary(uniqueKeysWithValues: all.compactMap { words in
            let place = words.dropFirst().compactMap(Double.init)
            guard place.count == 4 else { return nil }
            return (words[0].replacingOccurrences(of: "_", with: " "), CGRect(x: place[0], y: place[1], width: place[2], height: place[3]))
        })
    }

    func end() {
        output.fileHandleForReading.readabilityHandler = nil
        process.terminate()
        try? FileManager.default.removeItem(at: folder)
    }
}

/// The marks on a real display, with the real Accessibility and the window of another program. It shows windows, so it runs only
/// on GitHub, whose Macs nobody uses, and alone, because it takes the time. It presses nothing.
@MainActor @Suite(.serialized, .enabled(if: ProcessInfo.processInfo.environment["GITHUB_ACTIONS"] == "true" && ProcessInfo.processInfo.environment["MAXIMUS_REAL_MARKS"] == "1")) struct RealMarkTests {
    @MainActor private final class Rig {
        let link = MarkLink(), session: Session, panel: OwnPanel, area = CGDisplayBounds(CGMainDisplayID())
        private var count = 0

        init() {
            let clock = SystemClock(), computer = PracticeComputer(world: PracticeWorld(), clock: clock), area = area
            session = Session(
                core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: link, clock: clock,
                destination: "test", marks: MarkFinder(hidden: HiddenApps([]), screen: .real) { $0 == 1 ? area : nil })
            // As the app shows it.
            panel = OwnPanel(content: OverlayView(session: session, hasButtons: false).ignoresSafeArea(), fitsContent: false)
            panel.ignoresMouseEvents = true
            if let screen = NSScreen.screens.first { panel.setFrame(screen.frame, display: true) }
            panel.orderFrontRegardless()
            session.connect()
            session.submit("Where is it?")
            link.onEvent?(.task(["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": "Work"]))
        }

        /// - Returns: how long it took until the mark was there.
        func mark(_ name: String, at point: CGPoint) async throws -> Double {
            session.clearDrawings()
            count += 1
            let place = DisplaySpace.point(point, in: area), began = ContinuousClock.now
            link.onEvent?(.action([
                "v": 1, "epoch": 1, "task": "t", "rev": 1, "id": .string("m\(count)"), "frame": 1, "display": 1, "ask": 1, "kind": "point",
                "x": .number(place.x), "y": .number(place.y), "text": .string(name),
            ]))
            while session.drawings.first?.place == nil, ContinuousClock.now - began < .seconds(2) { try await Task.sleep(for: .milliseconds(1)) }
            return (ContinuousClock.now - began) / .milliseconds(1)
        }

        var frame: CGRect? {
            session.drawings.first?.frame.map {
                CGRect(
                    x: area.minX + $0.x / 1000 * area.width, y: area.minY + $0.y / 1000 * area.height, width: $0.width / 1000 * area.width,
                    height: $0.height / 1000 * area.height)
            }
        }

        func wait(_ seconds: Double = 5, until isDone: () -> Bool) async throws -> Bool {
            let began = ContinuousClock.now
            while !isDone(), ContinuousClock.now - began < .seconds(seconds) { try await Task.sleep(for: .milliseconds(10)) }
            return isDone()
        }

        /// What a person sees.
        func screenshot() async throws -> MarkPicture? {
            try await Task.sleep(for: .milliseconds(150))
            let file = FileManager.default.temporaryDirectory.appending(path: "maximus-\(UUID().uuidString).png")
            defer { try? FileManager.default.removeItem(at: file) }
            let process = Process()
            process.executableURL = URL(filePath: "/usr/sbin/screencapture")
            process.arguments = ["-x", "-m", file.path]
            try process.run()
            process.waitUntilExit()
            guard let data = try? Data(contentsOf: file), let bitmap = NSBitmapImageRep(data: data) else { return nil }
            return MarkPicture(bitmap: bitmap, scale: CGFloat(bitmap.pixelsWide) / area.width)
        }
    }

    private static func isNear(_ one: CGRect?, _ other: CGRect?) -> Bool {
        guard let one, let other else { return false }
        return one.isNearly(other, within: 2)
    }

    @Test func marksFollowARealWindow() async throws {
        guard AXIsProcessTrusted() else {
            print("REAL MARKS: this Mac does not let the test use Accessibility")
            return
        }
        NSApplication.shared.setActivationPolicy(.accessory)
        let other = try OtherApp()
        defer { other.end() }
        _ = try await other.hear("ready")
        try await Task.sleep(for: .seconds(1))
        let rig = Rig()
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

    private func moves(_ rig: Rig, _ other: OtherApp) async throws {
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
