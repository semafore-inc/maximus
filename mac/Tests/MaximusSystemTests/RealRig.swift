import AppKit
import MaximusDemo
import MaximusKit
import MaximusRustCore
import SwiftUI

@testable import MaximusSystem
@testable import MaximusUI

/// Another program with a made-up window, which says itself where its controls are.
@MainActor final class OtherApp {
    private let process = Process(), input = Pipe(), output = Pipe(), folder: URL
    private var lines: [String] = []

    /// - Parameter name: the program in `scripts/tests/small`.
    init(_ name: String) throws {
        folder = FileManager.default.temporaryDirectory.appending(path: "maximus-window-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let source = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../scripts/tests/small/\(name).swift").standardizedFileURL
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

/// The marks as the app shows them, over the real display.
@MainActor final class RealRig {
    let link = MarkLink(), session: Session, finder: MarkFinder, panel: OwnPanel, area = CGDisplayBounds(CGMainDisplayID())
    private var count = 0

    init() {
        let clock = SystemClock(), computer = PracticeComputer(world: PracticeWorld(), clock: clock), area = area
        finder = MarkFinder(hidden: HiddenApps([]), screen: .real) { $0 == 1 ? area : nil }
        session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: link, clock: clock,
            destination: "test", marks: finder)
        // As the app shows it.
        panel = ScreenOverlay.panel(for: OverlayView(session: session))
        if let screen = NSScreen.screens.first { panel.setFrame(screen.frame, display: true) }
        panel.orderFrontRegardless()
        session.connect()
        session.submit("Where is it?")
        link.onEvent?(.task(["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": "Work"]))
    }

    /// - Returns: how long it took until the mark was there.
    func mark(_ name: String, at point: CGPoint, width: Double? = nil) async throws -> Double {
        let began = ContinuousClock.now
        draw(name, at: point, width: width)
        while session.drawings.first?.place == nil, ContinuousClock.now - began < .seconds(4) { try await Task.sleep(for: .milliseconds(1)) }
        return (ContinuousClock.now - began) / .milliseconds(1)
    }

    var isLooking: Bool { session.drawings.first.map { $0.place == nil } ?? false }

    func draw(_ name: String, at point: CGPoint, width: Double? = nil) {
        session.clearDrawings()
        count += 1
        let place = DisplaySpace.point(point, in: area)
        var fields: [String: JSONValue] = [
            "v": 1, "epoch": 1, "task": "t", "rev": 1, "id": .string("m\(count)"), "frame": 1, "display": 1, "ask": 1, "kind": "point",
            "x": .number(place.x), "y": .number(place.y), "text": .string(name),
        ]
        if let width { (fields["kind"], fields["w"], fields["h"]) = ("highlight", .number(width / area.width * 1000), 25) }
        link.onEvent?(.action(.object(fields)))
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
