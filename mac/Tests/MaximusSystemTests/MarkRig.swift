import AppKit
import ApplicationServices
import MaximusDemo
import MaximusKit
import MaximusRustCore
import SwiftUI

@testable import MaximusSystem
@testable import MaximusUI

/// A server that only says what the test says.
@MainActor final class MarkLink: ServerLink {
    var onEvent: ((ServerEvent) -> Void)?
    var sent: [String] = []
    func connect() { onEvent?(.connection(up: true)) }
    func disconnect() {}
    func need(_ need: Need) {}
    func screen(isAway: Bool) {}
    func pace(_ rate: Int?) {}
    func send(track: String, payload: JSONValue) { sent.append(track) }
    func send(_ frame: CapturedFrame) {}
    func send(samples: [Float]) {}
    func drop(_ why: Dropping) {}
}

/// The whole way of a mark: the server's action, the Rust core, the session, the look for the control on a made-up screen,
/// and the drawing. No window is shown, and nothing is asked of macOS or another app.
@MainActor final class MarkRig {
    let made: MadeUpScreen
    let link = MarkLink()
    let session: Session
    let finder: MarkFinder
    let hidden = HiddenApps([])
    /// What the bar was asked to keep free.
    private(set) var aims: [ScreenPoint] = []
    /// How often that was for a step, or for the end of the work.
    private(set) var steps = 0
    private var ask = 1

    /// - Parameter snaps: without it, a mark stays where the model said.
    init(_ made: MadeUpScreen, area: CGRect = MadeUpScreen.area, snaps: Bool = true, hides: Set<String> = [], longestGuess: TimeInterval = MarkFinder.longestGuess) {
        self.made = made
        made.answerAtOnce()
        hidden.replace(hides)
        finder = MarkFinder(hidden: hidden, screen: made.screen, longestGuess: longestGuess) { $0 == 1 ? area : nil }
        let clock = SystemClock(), computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: link,
            clock: clock, destination: "test", marks: snaps ? finder : nil)
        session.onAim = { [weak self] points, _ in
            self?.aims = points
            self?.steps += 1
            return false
        }
        session.onMarks = { [weak self] in self?.aims = $0 }
        session.connect()
        session.submit("Where is it?")
        task()
    }

    func task(ask: Int = 1, state: String = "working") {
        self.ask = ask
        link.onEvent?(.task([
            "v": 1, "epoch": 1, "task": "t", "rev": .number(Double(ask)), "ask": .number(Double(ask)), "state": .string(state), "title": "Work",
        ]))
    }

    func act(_ id: String, _ fields: [String: JSONValue], display: Int = 1) {
        let base: [String: JSONValue] = [
            "v": 1, "epoch": 1, "task": "t", "rev": .number(Double(ask)), "id": .string(id), "frame": 1, "display": .number(Double(display)),
            "ask": .number(Double(ask)),
        ]
        link.onEvent?(.action(.object(base.merging(fields) { $1 })))
    }

    func point(_ x: Double, _ y: Double, _ text: String, id: String = "a", kind: String = "point") {
        act(id, ["kind": .string(kind), "x": .number(x), "y": .number(y), "text": .string(text)])
    }

    /// Changes the made-up screen while nobody reads it.
    func change(_ change: () -> Void) { finder.looks.sync { finder.queue.sync(execute: change) } }

    var mark: Drawing? { session.drawings.first }

    /// Waits for something that happens on another thread, for ten seconds and a hundred looks at least. A Mac that runs all tests
    /// at once can keep the main thread busy for more than a minute. Then the ten seconds are over before the answer had its turn.
    @discardableResult func wait(until isDone: @MainActor () -> Bool) async -> Bool {
        let end = ContinuousClock.now + .seconds(10)
        var looks = 0
        while ContinuousClock.now < end || looks < 100 {
            if isDone() { return true }
            looks += 1
            try? await Task.sleep(for: .milliseconds(2))
        }
        return isDone()
    }

    /// The drawings as they lie over the screen.
    func picture(_ size: CGSize, scale: CGFloat, background: Color = .white) throws -> MarkPicture {
        let view = NSHostingView(rootView: OverlayView(session: session).frame(width: size.width, height: size.height).background(background))
        view.frame = CGRect(origin: .zero, size: size)
        view.layoutSubtreeIfNeeded()
        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: Int(size.width * scale), pixelsHigh: Int(size.height * scale), bitsPerSample: 8, samplesPerPixel: 4,
            hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
        else { throw NoAnswer() }
        bitmap.size = size
        view.cacheDisplay(in: view.bounds, to: bitmap)
        return MarkPicture(bitmap: bitmap, scale: scale)
    }
}

/// The pixels of the drawings, asked in points from the upper left.
struct MarkPicture {
    let bitmap: NSBitmapImageRep
    let scale: CGFloat

    struct Pixel { let red: Int, green: Int, blue: Int }

    func pixel(_ x: Int, _ y: Int) -> Pixel? {
        guard x >= 0, y >= 0, x < bitmap.pixelsWide, y < bitmap.pixelsHigh, let data = bitmap.bitmapData else { return nil }
        let at = y * bitmap.bytesPerRow + x * bitmap.bitsPerPixel / 8
        return Pixel(red: Int(data[at]), green: Int(data[at + 1]), blue: Int(data[at + 2]))
    }

    /// The colour of the marks.
    static func isMark(_ pixel: Pixel) -> Bool { pixel.red > 150 && pixel.green < 70 && (50...140).contains(pixel.blue) }

    /// From a point outwards in all four directions: where the line around it begins. Nothing if there is none.
    func ring(around point: CGPoint) -> CGRect? {
        let (x, y) = (Int(point.x * scale), Int(point.y * scale))
        func steps(_ dx: Int, _ dy: Int) -> CGFloat? {
            var step = 0
            while let pixel = pixel(x + dx * step, y + dy * step) {
                if Self.isMark(pixel) { return CGFloat(step) / scale }
                step += 1
            }
            return nil
        }
        guard let left = steps(-1, 0), let right = steps(1, 0), let up = steps(0, -1), let down = steps(0, 1) else { return nil }
        return CGRect(x: point.x - left, y: point.y - up, width: left + right, height: up + down)
    }
}
