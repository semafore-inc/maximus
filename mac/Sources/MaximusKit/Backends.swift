import CoreGraphics
import Foundation

// Everything that touches the computer sits behind one of these, so tests and the demo use fakes.

/// A picture of the screen, already without hidden apps and Maximus's own windows.
public struct CapturedFrame: Sendable {
    public let number: Int
    public let display: Int
    public let image: CGImage
    /// What the system reports as changed since the last picture, in pixels. Empty for a full picture.
    public let changed: [CGRect]
    /// It has to be sent in full, because an earlier one may show something else than this display and these apps.
    public let isFull: Bool
    /// When the screen looked like this, on the device's clock, if the system says so. It can take a while to get here.
    public let takenAt: UInt64?
    /// It was taken before the last step ended, and only came after that. So it does not show what the step did.
    public var isLate = false
    /// The parts of the display that matter most, the most important first: around what the last step did, and the window in
    /// front. They only decide what goes first. Nothing is left out for good.
    public var focus: [ScreenPart] = []
    /// To tell later whether a spot still looks the same. Without it, the main thread has to make one.
    public let sketch: ScreenSketch?
    public init(
        number: Int, display: Int, image: CGImage, changed: [CGRect], isFull: Bool, takenAt: UInt64? = nil, sketch: ScreenSketch? = nil
    ) {
        self.number = number
        self.display = display
        self.image = image
        self.changed = changed
        self.isFull = isFull
        self.takenAt = takenAt
        self.sketch = sketch
    }
}

/// A sharp view of a part of one display, with every pixel that the display has there. Like a picture, it is already
/// without hidden apps and Maximus's own windows.
public struct CapturedDetail: Sendable {
    public let image: CGImage
    public let display: Int
    public let part: ScreenPart
    /// The app's number of the newest picture when this was taken.
    public let frame: Int
    /// The name of the server's question, if it asked.
    public let look: String?
    public init(image: CGImage, display: Int, part: ScreenPart, frame: Int, look: String?) {
        (self.image, self.display, self.part, self.frame, self.look) = (image, display, part, frame, look)
    }
}

/// Why the pictures of the screen ended by themselves.
public struct CaptureFailure: Equatable, Sendable {
    public enum Kind: Sendable {
        /// The person ended them, with the button that macOS has for it.
        case ended
        /// It may work again in a moment, as after the Mac wakes or a display was unplugged.
        case passing
        /// Trying again changes nothing before the person does something.
        case lasting
    }
    public let reason: String
    public let kind: Kind
    public init(_ reason: String, _ kind: Kind) { (self.reason, self.kind) = (reason, kind) }
}

@MainActor public protocol ScreenCapturing: AnyObject {
    var onFrame: ((CapturedFrame) -> Void)? { get set }
    var onFailure: ((CaptureFailure) -> Void)? { get set }
    /// The screen changed, and no picture of that comes: it was held back or could not be made.
    var onMissing: (() -> Void)? { get set }
    func start()
    func stop()
    /// A step is about to be carried out on this display. Whoever can show only one display at a time turns to it.
    func show(display: Int)
    /// A sharp view of a part of a display, as it is now. Nothing if there is none: the pictures are off or show another
    /// display, or something that must not be seen could be in it.
    func detail(of part: ScreenPart, display: Int, reply: @escaping @MainActor (CGImage?) -> Void)
}

extension ScreenCapturing {
    public func show(display: Int) {}
    public func detail(of part: ScreenPart, display: Int, reply: @escaping @MainActor (CGImage?) -> Void) { reply(nil) }

    /// For one that gives every picture it takes.
    public var onMissing: (() -> Void)? {
        get { nil }
        set {}
    }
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

/// Says how a step ended, and from when a picture can show what it did, on the device's clock: when its last input was sent, or
/// just before the last key went down. Without a time, it ended just now.
public struct StepReply: Sendable {
    private let tell: @MainActor (Outcome, UInt64?, JSONValue?) -> Void
    public init(_ tell: @escaping @MainActor (Outcome, UInt64?) -> Void) { self.tell = { outcome, ms, _ in tell(outcome, ms) } }
    public init(observing tell: @escaping @MainActor (Outcome, UInt64?, JSONValue?) -> Void) { self.tell = tell }
    @MainActor public func callAsFunction(_ outcome: Outcome, at ms: UInt64? = nil, facts: JSONValue? = nil) { tell(outcome, ms, facts) }
}

@MainActor public protocol InputPerforming: AnyObject {
    /// Carries out one action if the control is still the one that was checked. Nothing is expected for actions that
    /// have no control, such as opening an app.
    func perform(_ action: Action, expecting: ControlReading?, reply: StepReply)
    /// Lets go of every key and button. Once it returns, nothing from an earlier `perform` may be sent.
    func releaseAll()
}

public enum ServerEvent: Sendable, Equatable {
    case connection(up: Bool)
    case ready(JSONValue)
    /// Whether the server can hear from now on, for this connection. Until then `ready` has said it.
    case voice(Bool)
    case task(JSONValue)
    case action(JSONValue)
    case say(JSONValue)
    /// The newest picture that the server has seen, by the app's own number.
    case seen(JSONValue)
    /// Numbers about the pictures, for the person to look at.
    case speed(JSONValue)
    /// The server asks for a sharp view of a part of the screen.
    case look(JSONValue)
    /// `sentence` is the server's number for what the words belong to.
    case speech(SpeechState, text: String, sentence: UInt64? = nil)
    /// Nothing more comes for this sentence. `isCut`: its end was not understood.
    case sentenceOver(UInt64, isCut: Bool)
    case link(LinkState)
    /// Something that the person should know, in words for them.
    case problem(String)
}

/// What the server is needed for at the moment.
public enum Need: Sendable, Equatable {
    case nothing
    /// The person opened the bar or began to write, so words may follow.
    case soon
    /// The microphone is on, and nobody has asked for anything.
    case listening
    /// The person asked for something, and it is not over yet.
    case task
}

@MainActor public protocol ServerLink: AnyObject {
    var onEvent: ((ServerEvent) -> Void)? { get set }
    func connect()
    /// Ends the connection for good. Nothing more needs to be said, and it may be called again.
    func disconnect()
    /// Ends the connection for now. What the core told as a fact and may not have arrived goes out if there is a next one.
    func rest()
    /// The person does not want to wait for a connection that is being made. One that is only for the time of a use goes away.
    func stopConnecting()
    func send(track: String, payload: JSONValue)
    func send(_ frame: CapturedFrame)
    /// Only a server that said so takes it. Like a picture, it can be dropped until it has left.
    func send(_ detail: CapturedDetail)
    func send(samples: [Float])
    /// What waits to be sent and is not under way yet must never leave. Once it returns, nothing from before may be handed
    /// on.
    func drop(_ why: Dropping)
    /// Said when the person opens the bar, types or presses Talk, and again and again while there is a connection. Without one, it is only
    /// said for what the person does, so it may be taken as their wish to connect.
    func need(_ need: Need)
    /// The screen is locked or asleep, or no longer is.
    func screen(isAway: Bool)
    /// The most pictures a second from now on, if there is a limit.
    func pace(_ rate: Int?)
    /// The person or a step did something at this moment on the device's clock. The first picture that was taken since
    /// shows what came of it, and should not wait for the pace of the live view.
    func fresh(from ms: UInt64)
}

extension ServerLink {
    /// Most connections stay, whether they are needed or not.
    public func need(_ need: Need) {}
    public func screen(isAway: Bool) {}
    public func pace(_ rate: Int?) {}
    public func fresh(from ms: UInt64) {}
    public func send(_ detail: CapturedDetail) {}
    public func rest() { disconnect() }
    public func stopConnecting() {}
}

@MainActor public protocol SessionClock: AnyObject {
    var nowMs: UInt64 { get }
    func at(_ ms: UInt64, _ work: @escaping @MainActor () -> Void)
}

/// Goes on while the computer sleeps, as the contract asks. Otherwise an approval, a limit of the core or a wait for the
/// next connection would last as much longer as the sleep did.
@MainActor public final class SystemClock: SessionClock {
    private var waiting: [(at: UInt64, order: Int, work: @MainActor () -> Void)] = []
    private var order = 0
    /// A day at most. Whoever waits longer is asked again then, and no number is too large.
    private static let mostMs: UInt64 = 86_400_000

    public init() {}
    public var nowMs: UInt64 { Self.now }
    /// The same from any thread.
    public nonisolated static var now: UInt64 { clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1_000_000 }
    /// The system gives times on a clock that stands still during sleep. For one of the last moments, this is the same on the
    /// clock of the app.
    public nonisolated static func time(awakeMs: Double) -> UInt64 {
        time(awakeMs: awakeMs, slept: (Double(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)) - Double(clock_gettime_nsec_np(CLOCK_UPTIME_RAW))) / 1e6)
    }
    /// Rather a moment too early: a picture that only seems to be older proves nothing about a step.
    nonisolated static func time(awakeMs: Double, slept: Double) -> UInt64 {
        let ms = awakeMs + max(0, slept)
        return ms.isFinite ? UInt64(min(max(0, ms), 9e15)) : 0
    }
    public func at(_ ms: UInt64, _ work: @escaping @MainActor () -> Void) {
        let now = nowMs
        let wait = ms > now ? min(ms - now, Self.mostMs) : 0
        let due = now + wait
        order += 1
        waiting.append((due, order, work))
        guard wait > 0 else { return DispatchQueue.main.async { MainActor.assumeIsolated { self.run(until: due) } } }
        // The timers of Dispatch stand still during sleep. This one is due at once after waking.
        let end = ContinuousClock.now + .milliseconds(Int(wait))
        Task { @MainActor in
            try? await Task.sleep(until: end, tolerance: .zero, clock: .continuous)
            run(until: due)
        }
    }

    /// Several can be due at once, after a sleep or while the app was busy, and they wake in any order. What was due first
    /// comes first.
    private func run(until due: UInt64) {
        let end = max(due, nowMs)
        let ready = waiting.filter { $0.at <= end }.sorted { ($0.at, $0.order) < ($1.at, $1.order) }
        waiting.removeAll { $0.at <= end }
        for one in ready { one.work() }
    }
}

/// Time that moves only when told to. For tests.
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
            nowMs = max(nowMs, next.at)
            next.work()
        }
        nowMs = end
    }

    /// The Mac sleeps: time goes on, and what was due happens only when it wakes.
    public func sleep(for ms: UInt64) {
        nowMs += ms
        advance(by: 0)
    }
}
