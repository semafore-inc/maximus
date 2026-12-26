/// The server has no place for a connection yet, and says so. This is no failure: the app asks again by itself, for as long as
/// somebody wants the connection. Only the person's own app at Semafore has a limit.
public enum ServerWait: Sendable, Equatable {
    /// It is starting, because somebody asked. Roughly how many minutes are left, if anybody can say.
    case starting(minutes: Int?)
    /// A call to Semafore has no answer yet. Most likely a copy of the server has to start there, and the call is let in as soon as that is
    /// ready. The network can be the reason as well, so the words have to be true for both. `isLong`: it took longer than ``promisedMs``.
    case held(isLong: Bool)
    /// Every place is taken.
    case full
    /// It has too much to do at this moment.
    case busy
    /// Whoever runs it has to look. The app still asks, but seldom.
    case cannotStart
    /// Somebody else needed the place while nobody used it here. It comes back as soon as the person uses Maximus.
    case madeRoom

    /// Whether even the person can only wait. Then Stop ends the wait.
    public var isForAll: Bool { self != .madeRoom }

    /// More than a day is no answer, and less than nothing neither.
    public static func starting(seconds: Double?) -> ServerWait {
        guard let seconds, (0...86_400).contains(seconds) else { return .starting(minutes: nil) }
        return .starting(minutes: max(1, Int((seconds / 60).rounded(.up))))
    }

    public var words: String {
        switch self {
        case .starting(nil): "Maximus is starting. This can take a while"
        case .starting(1): "Maximus is starting. About a minute left"
        case .starting(let minutes?): "Maximus is starting. About \(minutes) minutes left"
        case .held(false): "Waiting for Semafore. If Maximus has to start there, this can take up to 2 minutes"
        case .held(true): "Still waiting for Semafore. This can take a while"
        case .full: "All places are taken. Maximus keeps trying"
        case .busy: "The Maximus server has too much to do at the moment. Maximus keeps trying"
        case .cannotStart: "The Maximus server cannot start. Please tell whoever runs it"
        case .madeRoom: "Somebody else needed the place. Maximus comes back when you use it"
        }
    }
    /// After ``patienceMs``, when only the person can go on.
    public var overWords: String {
        switch self {
        case .starting: "Maximus did not start in time. Press Retry to go on waiting, or try again later."
        case .held: "Semafore did not answer in time. Press Retry to go on waiting, or try again later."
        case .full: "All places are still taken. Press Retry to go on waiting, or try again later."
        case .busy: "The Maximus server still has too much to do. Press Retry to go on waiting, or try again later."
        case .cannotStart, .madeRoom: words
        }
    }
    public var state: String {
        switch self {
        case .starting: "Starting"
        case .held, .full, .busy: "Waiting"
        case .madeRoom: "Resting"
        case .cannotStart: "Not started"
        }
    }

    /// How long to go on by itself where there is a limit. A cold start took more than two minutes, and nobody wants to wait for
    /// ever for something that will not come.
    /// - Returns: nothing if there is no end. Whoever has to look at the server may need hours, and it is asked seldom.
    public var patienceMs: UInt64? {
        switch self {
        // Ten minutes are normal for a large model, if the server says so.
        case .starting(let minutes?): max(Self.usualPatienceMs, UInt64(minutes) * 120_000)
        case .starting(nil), .held, .full, .busy: Self.usualPatienceMs
        case .cannotStart, .madeRoom: nil
        }
    }
    static let usualPatienceMs: UInt64 = 240_000

    /// How long one call is held at most. A copy took 80 to 100 s to start, so this is half as long again. It is shorter than the time in
    /// which a typed request counts (``Session/freshMs``): if a call dies without a word, the next one can still bring that request.
    public static let longestHoldMs: UInt64 = 150_000
    /// What ``words`` promise for ``held``. After that they would not be true any more.
    public static let promisedMs: UInt64 = 120_000

    static let usualMs = 10_000
    static let roomMs: UInt64 = 300_000
    /// How long to wait before asking again, from what the server said.
    /// - Parameter spread: from 1 to 1.2, so that not all apps ask at once.
    public func pauseMs(_ seconds: Double?, spread: Double) -> UInt64 {
        if self == .madeRoom { return Self.roomMs }
        let said = seconds.flatMap { $0.isFinite && $0 > 0 ? min($0, 3600) * 1000 : nil } ?? Double(Self.usualMs)
        let least = self == .cannotStart ? 60_000.0 : 1000
        return UInt64(max(said, least) * spread)
    }
}
