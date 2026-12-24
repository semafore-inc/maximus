import CoreGraphics
import Foundation

// Everything that touches the computer sits behind one of these, so tests and the demo use fakes.

/// A picture of the screen, already without hidden apps and Maximus's own windows.
public struct CapturedFrame: Sendable {
    public let number: Int
    public let display: Int
    public let image: CGImage
    /// Areas that differ from the last picture, in the picture's pixels. Empty for a full picture.
    public let changed: [CGRect]
    public let isFull: Bool
    public init(number: Int, display: Int, image: CGImage, changed: [CGRect], isFull: Bool) {
        self.number = number
        self.display = display
        self.image = image
        self.changed = changed
        self.isFull = isFull
    }
}

@MainActor public protocol ScreenCapturing: AnyObject {
    var onFrame: ((CapturedFrame) -> Void)? { get set }
    var onFailure: ((String) -> Void)? { get set }
    func start()
    func stop()
}

@MainActor public protocol MicrophoneCapturing: AnyObject {
    /// 16 kHz mono samples, from -1 to 1.
    var onSamples: (([Float]) -> Void)? { get set }
    var onFailure: ((String) -> Void)? { get set }
    /// Some of what was said is missing here, as when a headset comes or goes. Never called for `stop` and `start`.
    var onGap: (() -> Void)? { get set }
    func start()
    func stop()
}

@MainActor public protocol TargetReading: AnyObject {
    func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void)
}

@MainActor public protocol InputPerforming: AnyObject {
    /// Carries out one action if the control is still the one that was checked. Nothing is expected for actions that
    /// have no control, such as opening an app.
    func perform(_ action: Action, expecting: ControlReading?, reply: @escaping @MainActor (Outcome) -> Void)
    /// Lets go of every key and button. Once it returns, nothing from an earlier `perform` may be sent.
    func releaseAll()
}

public enum ServerEvent: Sendable, Equatable {
    case connection(up: Bool)
    case ready(JSONValue)
    case task(JSONValue)
    case action(JSONValue)
    case say(JSONValue)
    case speech(SpeechState, text: String)
    case link(LinkState)
    /// Something that the person should know, in words for them.
    case problem(String)
}

@MainActor public protocol ServerLink: AnyObject {
    var onEvent: ((ServerEvent) -> Void)? { get set }
    func connect()
    /// Ends the connection for good. Nothing more needs to be said, and it may be called again.
    func disconnect()
    func send(track: String, payload: JSONValue)
    func send(_ frame: CapturedFrame)
    func send(samples: [Float])
    /// What waits to be sent and is not under way yet must never leave. Once it returns, nothing from before may be handed
    /// on.
    func drop(_ why: Dropping)
}

@MainActor public protocol SessionClock: AnyObject {
    var nowMs: UInt64 { get }
    func at(_ ms: UInt64, _ work: @escaping @MainActor () -> Void)
}

@MainActor public final class SystemClock: SessionClock {
    public init() {}
    public var nowMs: UInt64 { DispatchTime.now().uptimeNanoseconds / 1_000_000 }
    public func at(_ ms: UInt64, _ work: @escaping @MainActor () -> Void) {
        let now = nowMs
        // A day at most. Whoever waits longer is asked again then, and no number is too large.
        let wait = ms > now ? min(ms - now, 86_400_000) : 0
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(Int(wait))) {
            MainActor.assumeIsolated(work)
        }
    }
}

/// Time that moves only when told to. For tests, and for playing the demo at full speed.
@MainActor public final class ManualClock: SessionClock {
    public private(set) var nowMs: UInt64 = 0
    private var waiting: [(at: UInt64, order: Int, work: @MainActor () -> Void)] = []
    private var order = 0
    public init() {}

    public func at(_ ms: UInt64, _ work: @escaping @MainActor () -> Void) {
        order += 1
        waiting.append((max(ms, nowMs), order, work))
    }

    public func advance(by ms: UInt64) {
        let end = nowMs + ms
        while let next = waiting.filter({ $0.at <= end }).min(by: { ($0.at, $0.order) < ($1.at, $1.order) }) {
            waiting.removeAll { $0.order == next.order }
            nowMs = next.at
            next.work()
        }
        nowMs = end
    }
}
