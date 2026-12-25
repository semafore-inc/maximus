import Foundation

/// How long to wait before the service is asked for the next grant. A grant costs the person a part of their day, even if
/// nothing comes of it, so the waits grow with each connection that failed or was over soon, up to a minute. After many
/// grants in a row that led to nothing, only the person can go on.
struct Pace: Sendable {
    /// After one failure, after two, and so on.
    static let waits: [Duration] = [.seconds(1), .seconds(3), .seconds(8), .seconds(20), .seconds(40), .seconds(60)]
    /// A session of this length was a good one. It is longer than the longest wait: two Macs of one person that take the only
    /// session from each other must not both count that as good.
    static let good = Duration.seconds(180)
    /// So many grants in a row may lead to nothing. They cost seven minutes of the day.
    static let most = 10

    private(set) var failures = 0
    /// How many of them had a grant.
    private var wasted = 0
    private var hasGrant = false
    private var asked: ContinuousClock.Instant?
    private var opened: ContinuousClock.Instant?
    /// Whether it is known how the last one went.
    private var isCounted = true

    /// When the service may be asked next.
    /// - Parameter spread: from 1, so that not all Macs come back at the same moment.
    mutating func next(at now: ContinuousClock.Instant, spread: Double) -> ContinuousClock.Instant {
        if !isCounted {
            isCounted = true
            let wasGood = opened.map { now - $0 >= Self.good } == true
            failures = wasGood ? 0 : failures + 1
            wasted = wasGood ? 0 : wasted + (hasGrant ? 1 : 0)
        }
        guard let asked, failures > 0 else { return now }
        return max(now, asked + Self.waits[min(failures, Self.waits.count) - 1] * spread)
    }

    mutating func ask(at now: ContinuousClock.Instant) {
        (asked, opened, isCounted, hasGrant) = (now, nil, false, false)
    }
    mutating func grant() { hasGrant = true }
    /// The server is starting or full, and said when to ask again. Such an answer counts for nothing, also after a grant.
    mutating func wait() { (asked, opened, isCounted, hasGrant) = (nil, nil, true, false) }
    /// The app ended the session itself, so it was a good one, however short.
    mutating func rest() {
        guard opened != nil, !isCounted else { return }
        (failures, wasted, isCounted) = (0, 0, true)
    }
    /// Whether it is time to stop. Says so once, and then the person may try again.
    mutating func isOver() -> Bool {
        guard wasted >= Self.most else { return false }
        wasted = 0
        return true
    }
    mutating func open(at now: ContinuousClock.Instant) { opened = now }
    /// The service asked for more patience.
    mutating func slowDown() { failures = max(failures, 3) }
}
