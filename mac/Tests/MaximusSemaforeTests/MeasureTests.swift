import CoreGraphics
import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusSemafore

private let measuredRounds = Int(ProcessInfo.processInfo.environment["MAXIMUS_MEASURE"] ?? "") ?? 0

/// More than the time between two pictures that the server takes: 250 ms, or a second with semafore 0.1.1.
private let pauseMs = Int(ProcessInfo.processInfo.environment["MAXIMUS_MEASURE_PAUSE_MS"] ?? "") ?? 400

/// How long everything but the model takes. The made-up model answers at once. Runs only when asked to, on a quiet
/// computer: MAXIMUS_MEASURE=60 swift test --filter MeasureTests
@MainActor @Suite(.serialized, .enabled(if: RealServer.python != nil && measuredRounds > 0, "set MAXIMUS_MEASURE to a number of rounds"))
struct MeasureTests {
    private func report(_ name: String, _ times: [Duration]) {
        let sorted = times.map { Double($0.components.attoseconds) / 1e15 + Double($0.components.seconds) * 1000 }.sorted()
        func at(_ part: Double) -> String {
            String(format: "%.1f", sorted[min(sorted.count - 1, Int((part * Double(sorted.count)).rounded(.up)) - 1)])
        }
        print("MEASURED \(name): p50 \(at(0.5)) ms, p95 \(at(0.95)) ms, slowest \(at(1)) ms, \(sorted.count) rounds")
    }

    /// The size of a real screen, with something like text on it. Each one differs.
    static func bigPicture(_ number: Int) -> CGImage {
        let width = 1470, height = 956
        let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        context.setFillColor(CGColor(gray: 0.97, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        var state = UInt32(truncatingIfNeeded: number &+ 1)
        for line in 0..<60 {
            for word in 0..<40 {
                state = state &* 1_664_525 &+ 1_013_904_223
                context.setFillColor(CGColor(gray: Double(state >> 24) / 500, alpha: 1))
                context.fill(CGRect(x: 20 + word * 35, y: 10 + line * 15, width: 6 + Int(state >> 27), height: 8))
            }
        }
        return context.makeImage()!
    }

    @Test func finishedWordsToPerform() async throws {
        let bar = WholeApp.click("Bar"), line = WholeApp.click("Line")
        let server = try await RealServer(["answers": .array((0...measuredRounds).map { .string($0.isMultiple(of: 2) ? bar : line) })])
        let app = WholeApp(try server.place)
        try await app.connected()
        var toAction: [Duration] = [], toPerform: [Duration] = []
        for round in 1...measuredRounds {
            let start = ContinuousClock.now
            app.session.submit("Request \(round)")
            try await eventually { app.input.performed.count == round }
            toAction.append(app.actions[round - 1] - start)
            toPerform.append(app.input.performed[round - 1].at - start)
            app.session.stop()
            try await Task.sleep(for: .milliseconds(pauseMs))
        }
        report("finished words to the action's arrival", toAction)
        report("finished words to perform, with \(ActionSpeed.fast.travelMs) ms for the cursor", toPerform)
        app.session.shutDown()
    }

    /// The model is asked again when a picture shows what the last step did.
    @Test func changedPictureToPerform() async throws {
        let bar = WholeApp.click("Bar"), line = WholeApp.click("Line")
        let server = try await RealServer(["answers": .array((0...measuredRounds).map { .string($0.isMultiple(of: 2) ? bar : line) })])
        // The server asks once more if a step is done at once, and the made-up model has one answer for each picture.
        let app = WholeApp(try server.place, speed: .balanced)
        try await app.connected()
        var toAction: [Duration] = [], toPerform: [Duration] = []
        var number = 100
        app.session.submit("Go back and forth")
        try await eventually { app.input.performed.count == 1 }
        // The server gives up after 80 steps without a word from the person.
        for round in 2...min(max(2, measuredRounds), 75) {
            // The picture slot has to be free again: the server takes four a second.
            try await Task.sleep(for: .milliseconds(pauseMs))
            number += 1
            let image = Self.bigPicture(number)
            try #require(app.input.performed.count == round - 1, "it did not wait for the picture")
            let start = ContinuousClock.now
            app.screen.onFrame?(CapturedFrame(number: number, display: 1, image: image, changed: [], isFull: true))
            try await eventually { app.input.performed.count == round }
            toAction.append(app.actions[round - 1] - start)
            toPerform.append(app.input.performed[round - 1].at - start)
        }
        report("changed picture to the action's arrival", toAction)
        report("changed picture to perform, with \(ActionSpeed.balanced.travelMs) ms for the cursor", toPerform)
        print("MEASURED pictures of \(server.pictures.last?["bytes"]?.int ?? 0) bytes")
        app.session.shutDown()
    }
}
