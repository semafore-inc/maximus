import MaximusKit

/// The one place that decides whether the hosted Maximus is connected. The time of a session is counted there, whether or
/// not anything happens in it.
public struct Staying: Sendable {
    /// The person wants Maximus to see the screen all the time.
    var isLive: Bool
    /// How long after the last use.
    var quietMs: UInt64
    /// The screen is locked, or asleep.
    var isAway = false

    public init(isLive: Bool, quietMs: UInt64) { (self.isLive, self.quietMs) = (isLive, quietMs) }

    enum Answer: Equatable {
        case no, yes
        case until(UInt64)
    }

    /// `lastUse` is when the person did something last, or when the last task ended. Nothing if there was none.
    func answer(_ need: Need, lastUse: UInt64?) -> Answer {
        if isAway { return .no }
        if isLive || need == .task { return .yes }
        // A microphone that somebody forgot would use up the day, so it counts for no more than the last word.
        return lastUse.map { .until($0 + quietMs) } ?? .no
    }
}
