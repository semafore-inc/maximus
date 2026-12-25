import CoreGraphics
import Foundation
import MaximusKit
import MaximusRustCore
import Testing

@testable import MaximusSystem

/// Writes down when each step would have gone to the computer, and takes a little time over it, as macOS does.
private final class TimedEvents: EventPosting, @unchecked Sendable {
    private let lock = NSLock()
    private var times: [UInt64] = [], posted: [InputStep] = []
    var all: [UInt64] { lock.withLock { times } }
    var steps: [InputStep] { lock.withLock { posted } }
    func post(_ step: InputStep) {
        usleep(200)
        lock.withLock {
            times.append(DispatchTime.now().uptimeNanoseconds)
            posted.append(step)
        }
    }
}

@MainActor private final class QuietLink: ServerLink {
    var onEvent: ((ServerEvent) -> Void)?
    func connect() { onEvent?(.connection(up: true)) }
    func disconnect() {}
    var answers: [String] = []
    func send(track: String, payload: JSONValue) { answers.append(payload.text) }
    func send(_ frame: CapturedFrame) {}
    func send(samples: [Float]) {}
    func drop(_ why: Dropping) {}

    func task(rev: Int = 1, state: String = "working") {
        onEvent?(.task(["v": 1, "epoch": 1, "task": "t", "rev": .number(Double(rev)), "ask": 1, "state": .string(state), "title": "Typing"]))
    }
    func type(_ text: String) {
        onEvent?(.action([
            "v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "a", "frame": 1, "display": 1, "kind": "type",
            "text": .string(text), "target": ["label": "Notes", "role": "text area"],
        ]))
    }
}

@MainActor private final class FakeReader: TargetReading {
    let mac: FakeMac
    init(_ mac: FakeMac) { self.mac = mac }
    func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) { reply(mac.now.reading) }
}

@MainActor private final class NoScreen: ScreenCapturing {
    var onFrame: ((CapturedFrame) -> Void)?
    var onFailure: ((CaptureFailure) -> Void)?
    func start() {}
    func stop() {}
}

@MainActor private final class NoMicrophone: MicrophoneCapturing {
    var onSamples: (([Float]) -> Void)?
    var onFailure: ((String) -> Void)?
    var onGap: (() -> Void)?
    func start() {}
    func stop() {}
}

/// Typing must end within 50 ms of the moment Maximus learns that it should.
///
/// This runs the session, the Rust core and the input runner in real time, with a list in place of macOS. It leaves out
/// the time before (macOS telling Maximus about a key, and a busy main thread) and after (letters that macOS or the other
/// app already have, but have not shown yet).
@MainActor @Suite(.serialized) struct StopTimingTests {
    enum Way: String, CaseIterable, Sendable { case stop, escapeTwice, takeover, password, correction, done }

    static let limitMs = 50.0

    /// Milliseconds until the last letter, and whether anything was typed after the call had returned.
    private func trial(_ way: Way, afterMs wait: Int) async throws -> (ms: Double, typedLater: Bool) {
        let (mac, events, link, clock) = (FakeMac(), TimedEvents(), QuietLink(), SystemClock())
        let input = RealInput(events: events, around: mac.surroundings) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
        let session = Session(
            core: RustCore(), screen: NoScreen(), microphone: NoMicrophone(), targets: FakeReader(mac), input: input,
            link: link, clock: clock, destination: "test")
        session.connect()
        session.submit("Write it all down")
        link.task()
        // Just under the 20,000 characters that the core takes at once: several seconds of typing.
        link.type(String(repeating: "All of this is one very long text. ", count: 570))
        for _ in 0..<2000 where events.all.count < 3 { try await Task.sleep(for: .milliseconds(2)) }
        try #require(events.all.count >= 3, "typing began: \(link.answers)")
        try await Task.sleep(for: .milliseconds(wait))
        if way == .escapeTwice { session.escape() }

        let start = DispatchTime.now().uptimeNanoseconds
        switch way {
        case .stop: session.stop()
        case .escapeTwice: session.escape()
        case .takeover: session.personUsed(.mouse)
        case .password: session.passwordField(focused: true)
        case .correction: link.task(rev: 2)
        case .done: link.task(state: "done")
        }
        let returned = DispatchTime.now().uptimeNanoseconds
        try await Task.sleep(for: .milliseconds(60))
        let last = events.all.last ?? 0
        session.shutDown()
        // Until it has returned, nobody can be sure that it is over.
        return (Double(max(last, returned) - start) / 1_000_000, last > returned)
    }

    /// Calling off a drag or a press takes a few events more than letting go. They have to fit in the same time.
    @Test(arguments: ["drag", "click", "right_click"]) func aHeldButtonIsLetGoInTime(_ kind: String) async throws {
        let place = kind == "drag" ? CGPoint(x: 900, y: 900) : CGPoint(x: 100, y: 100)
        var times: [Double] = []
        // A click takes 20 ms, so on a busy Mac it can be over before the test calls it off. Then no button was held.
        for _ in 1...30 where times.count < 3 {
            let (mac, events) = (FakeMac(), TimedEvents())
            let input = RealInput(events: events, around: mac.surroundings) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
            let action = try Action(.object([
                "epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1, "kind": .string(kind), "x": 100, "y": 100, "x2": 900, "y2": 900,
            ]))
            var outcome: Outcome?
            input.perform(action, expecting: mac.now.reading, reply: StepReply { result, _ in outcome = result })
            while events.all.isEmpty { usleep(200) }
            let start = DispatchTime.now().uptimeNanoseconds
            input.releaseAll()
            let slow = Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000
            let steps = events.steps
            // Only the letting go has to be quick. The answer comes after the wait that the step was in.
            for _ in 0..<2000 where outcome == nil { try await Task.sleep(for: .milliseconds(5)) }
            try await Task.sleep(for: .milliseconds(60))
            #expect(events.steps == steps, "nothing comes after it has returned")
            if case .release(_, place, _) = steps.last {
                #expect(outcome == .done, "it was over, and nothing was called off")
            } else {
                #expect(outcome == .cut(partial: true))
                times.append(slow)
            }
        }
        try #require(times.count == 3, "the button was never held")
        #expect(times.min()! < Self.limitMs, "\(times)")
    }

    @Test(arguments: Way.allCases) func longTypingEndsWithinFiftyMilliseconds(_ way: Way) async throws {
        var slow = Double.infinity
        // The Mac may be busy with something else, so a slow round is repeated before it counts.
        for round in 1...3 {
            var times: [Double] = []
            for number in 0..<25 {
                let result = try await trial(way, afterMs: number % 13)
                #expect(!result.typedLater, "not a matter of speed: nothing may be typed once it has returned")
                times.append(result.ms)
            }
            times.sort()
            let nearlyAll = times[23]
            slow = nearlyAll
            print(String(format: "typing ends after %@: half within %.2f ms, 24 of 25 within %.2f ms, slowest %.2f ms (round %d)", way.rawValue, times[12], nearlyAll, times[24], round))
            if nearlyAll < Self.limitMs { break }
        }
        #expect(slow < Self.limitMs)
    }
}
