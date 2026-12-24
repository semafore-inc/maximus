import CoreGraphics
import Foundation
import ImageIO
import MaximusDemo
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusSemafore

private let measuredRounds = Int(ProcessInfo.processInfo.environment["MAXIMUS_MEASURE"] ?? "") ?? 0
/// How fast the made-up network is for what the app sends. Without it, there is none in the way.
private let megabits = Double(ProcessInfo.processInfo.environment["MAXIMUS_MEASURE_MEGABITS"] ?? "")
private let pauseMs = Int(ProcessInfo.processInfo.environment["MAXIMUS_MEASURE_PAUSE_MS"] ?? "") ?? 400

/// Only what changed goes to the real server, which puts the whole picture together again.
@MainActor @Suite(.serialized, .enabled(if: RealServer.python != nil, RealServer.missing), .timeLimit(.minutes(10)))
struct AreasTests {
    /// The connection alone, with a screen that this test paints.
    @MainActor private final class Painter {
        let clock = SystemClock()
        let link: ServerConnection
        var scene = Scene()
        private var number = 0
        private(set) var isUp = false

        init(_ place: ServerPlace, encoder: any PictureEncoding = JPEGEncoder()) async throws {
            link = ServerConnection(encoder: encoder, clock: clock) { SemaforeWire(place: place, token: nil) }
            link.onEvent = { [unowned self] in if case .connection(let up) = $0 { isUp = up } }
            link.connect()
            try await eventually { self.isUp }
        }

        func show() {
            number += 1
            link.send(CapturedFrame(number: number, display: 1, image: scene.image, changed: [], isFull: false, takenAt: clock.nowMs))
        }
    }

    /// Its first areas have a size, but cannot be decoded.
    @MainActor private final class Damaging: PictureEncoding {
        private let real = JPEGEncoder()
        private(set) var isDone = false
        private static func damaged(_ jpeg: Data) -> Data {
            // The scan names a table that does not exist.
            var jpeg = jpeg
            jpeg[jpeg.range(of: Data([0xFF, 0xDA]))!.lowerBound + 6] = 0x33
            return jpeg
        }
        func encode(_ image: CGImage, _ order: PictureOrder, reply: @escaping @MainActor (EncodedPicture?) -> Void) {
            real.encode(image, order) { [weak self] made in
                guard let self, !isDone, case .areas(let areas) = made?.content else { return reply(made) }
                isDone = true
                reply(EncodedPicture(.areas(areas.map {
                    PictureArea(x: $0.x, y: $0.y, width: $0.width, height: $0.height, data: Self.damaged($0.data))
                })))
            }
        }
    }

    /// Nothing changes on the screen any more, so only the connection itself can put it right.
    @Test func aStillScreenIsPutRightWhenAreasCannotBeRead() async throws {
        let server = try await RealServer()
        guard server.takesAreas else { return print("CHANGED AREAS ARE NOT TESTED: the server's semafore does not take them") }
        let damaging = Damaging()
        let painter = try await Painter(try server.place, encoder: damaging)
        painter.show()
        try await eventually { server.pictures.count == 1 }
        painter.scene.fill(20, 403, 60, 26, 0)
        try await Task.sleep(for: .milliseconds(300))
        painter.show()
        try await eventually(within: 10) { server.pictures.count == 2 }
        #expect(damaging.isDone && server.lines.contains { $0["unreadable"]?.int == 2 })
        #expect(server.pictures[1]["picture"]?.int == 3 && server.pictures[1]["areas"]?.int == 1)
        painter.link.disconnect()
    }

    private func open(_ file: URL) throws -> CGImage {
        let source = try #require(CGImageSourceCreateWithURL(file as CFURL, nil))
        return try #require(CGImageSourceCreateImageAtIndex(source, 0, nil))
    }

    @Test func theServerSeesTheScreenAsItIs() async throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "maximus-areas-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let server = try await RealServer(["keep": .string(folder.path)])
        let painter = try await Painter(try server.place)
        if !server.takesAreas { print("CHANGED AREAS ARE NOT TESTED: the server's semafore does not take them. Full pictures are.") }
        // The number of a picture is its place here, from 1.
        let kinds: [Scene.Kind?] = [nil, .typing, .typing, nil, .windowSwitch, .typing, .video, .scrolling, .typing, .typing]
        var screens: [CGImage] = []
        for (index, kind) in kinds.enumerated() {
            if kind == .typing {
                // A word that stands out, each time in another place.
                painter.scene.fill(20 + index * 97, 403, 60, 26, 0)
            } else if let kind {
                painter.scene.change(kind)
            }
            // Before the ninth, the person hides an app.
            if index == 8 {
                painter.scene.fill(200, 80, 1100, 760, 0.97)
                painter.link.drop(.appHidden)
            }
            painter.show()
            screens.append(painter.scene.image)
            try await eventually(within: 20) { server.pictures.count == index + 1 }
            try await Task.sleep(for: .milliseconds(server.takesAreas ? 100 : 700))
        }
        #expect(server.pictures.compactMap { $0["picture"]?.int } == Array(1...kinds.count))
        var furthest = 0.0
        for (index, screen) in screens.enumerated() {
            let far = await Scene.distance(try open(folder.appending(path: "\(index + 1).jpg")), screen)
            furthest = max(furthest, far)
            #expect(far < 10, "picture \(index + 1) is \(far) away from the screen")
            // The same look would notice an update that was not used.
            if index > 0, kinds[index] != nil {
                let change = await Scene.distance(screens[index - 1], screen)
                #expect(change > 20, "change \(index + 1) is only \(change)")
            }
        }
        print("The furthest of \(screens.count) pictures is \(furthest) away from the screen, of 255")
        if server.takesAreas {
            let areas = server.pictures.map { $0["areas"]?.int }
            #expect(areas[0] == 1 && areas[1] == 1 && areas[3] == 0, "\(areas): nothing changed before the fourth")
        }
        painter.link.disconnect()
    }

    /// MAXIMUS_MEASURE=60 MAXIMUS_MEASURE_MEGABITS=20 swift test --filter AreasTests
    @Test(.enabled(if: measuredRounds > 0, "set MAXIMUS_MEASURE to a number of rounds"), arguments: Scene.Kind.allCases, [false, true])
    func whatAChangeCosts(kind: Scene.Kind, inAreas: Bool) async throws {
        let server = try await RealServer(["areas": .bool(inAreas)])
        try #require(server.takesAreas == inAreas, "the server's semafore takes no areas")
        let relay = try await Relay(to: server.port, megabits: megabits)
        let painter = try await Painter(try ServerPlace("127.0.0.1:\(relay.port)"))
        painter.show()
        try await eventually { server.pictures.count == 1 }
        var times: [Double] = [], bytes: [Double] = []
        for round in 1...measuredRounds {
            try await Task.sleep(for: .milliseconds(pauseMs))
            painter.scene.change(kind)
            let (start, before) = (ContinuousClock.now, relay.bytesFromApp)
            painter.show()
            try await eventually { server.pictures.count == round + 1 }
            times.append((ContinuousClock.now - start) / .milliseconds(1))
            bytes.append(Double(relay.bytesFromApp - before) / 1000)
        }
        func at(_ part: Double, _ all: [Double]) -> String {
            String(format: "%.1f", all.sorted()[min(all.count - 1, Int((part * Double(all.count)).rounded(.up)) - 1)])
        }
        let joining = server.pictures.dropFirst().compactMap { $0["ms"]?.number }
        let mean = String(format: "%.1f", bytes.reduce(0, +) / Double(bytes.count))
        print(
            "MEASURED \(kind.rawValue), \(inAreas ? "areas" : "full pictures"): p50 \(at(0.5, times)) ms, p95 \(at(0.95, times)) ms,"
                + " p50 \(at(0.5, bytes)) KB, mean \(mean) KB, \(times.count) rounds"
                + (joining.isEmpty ? "" : ", of which the server puts it together in p50 \(at(0.5, joining)) ms"))
        painter.link.disconnect()
    }
}
