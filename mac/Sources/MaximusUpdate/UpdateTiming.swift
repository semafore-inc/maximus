import MaximusKit

/// What Maximus is doing, as far as an update needs to know.
public enum Doing: Sendable, Equatable {
    case nothing
    case working
    /// The connection is lost. A task that was running may go on when it comes back.
    case offline
}

/// Keeps updates out of the way of a task: none is shown and none is installed until it has been quiet for a moment.
@MainActor final class UpdateTiming {
    /// Between two sentences it is quiet too, so a moment without work is not enough.
    static let quietMs: UInt64 = 5000
    static let offlineMs: UInt64 = 120_000
    private static let lookMs: UInt64 = 1000

    private let clock: any SessionClock
    private let doing: () -> Doing
    /// Since when nothing at all has happened, and since when no task has been running, with or without a connection.
    private var quietSince: UInt64?
    private var idleSince: UInt64?
    private var waiting: (() -> Void)?
    private var isLooking = false

    init(clock: any SessionClock, doing: @escaping () -> Doing) {
        self.clock = clock
        self.doing = doing
    }

    /// Always waits for a moment of quiet, also if nothing happens right now: the next sentence may follow at once.
    /// The newest wish replaces an older one, which Sparkle has given up by then.
    func whenQuiet(_ work: @escaping () -> Void) {
        waiting = work
        (quietSince, idleSince) = (nil, nil)
        guard !isLooking else { return }
        isLooking = true
        look()
    }

    private func look() {
        let now = clock.nowMs
        let isDue: Bool
        switch doing() {
        case .working:
            (quietSince, idleSince) = (nil, nil)
            isDue = false
        case .nothing:
            // Also after a connection came back: a task that was running goes on just then.
            (quietSince, idleSince) = (quietSince ?? now, idleSince ?? now)
            isDue = now - (quietSince ?? now) >= Self.quietMs
        case .offline:
            // Counted from the first loss, for a server that takes the connection and hangs up again and again.
            (quietSince, idleSince) = (nil, idleSince ?? now)
            isDue = now - (idleSince ?? now) >= Self.offlineMs
        }
        if isDue {
            isLooking = false
            let work = waiting
            waiting = nil
            work?()
            return
        }
        clock.at(clock.nowMs + Self.lookMs) { [weak self] in self?.look() }
    }
}
