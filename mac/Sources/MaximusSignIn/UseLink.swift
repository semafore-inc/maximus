import MaximusKit
import MaximusLink

/// Connects when the person begins to use Maximus, and ends the connection a while after they stopped. `Staying` has the
/// rule. Only for the hosted Maximus and for the person's own app at Semafore, where each minute of a session counts.
///
/// Meanwhile the core knows that there is no connection. It keeps words that were typed, and sends them once there is one.
@MainActor public final class UseLink: ServerLink {
    public var onEvent: ((ServerEvent) -> Void)?

    /// After a connection that came back when nobody used it any more. What was left to say goes out first.
    static let soonMs: UInt64 = 10_000

    private let inner: any ServerLink
    private let entry: any ServerEntry
    private let clock: any SessionClock
    private var staying: Staying
    private var needed = Need.nothing
    private var lastUse: UInt64?
    /// Whether the inner link has been asked to connect, and to go on trying.
    private var isJoined = false
    private var isUp = false
    private var isRefused = false
    /// The server is starting or full. That can take longer than anybody would wait without doing something.
    private var isWaiting = false
    /// The person wanted more than to look at the bar.
    private var isAsked = false
    /// The session hears that it is over, and what it says meanwhile is no new wish.
    private var isEnding = false
    /// Goes up with every change, so that only the newest wait counts.
    private var turn = 0

    public init(_ inner: any ServerLink, entry: any ServerEntry, staying: Staying, clock: any SessionClock) {
        (self.inner, self.entry, self.staying, self.clock) = (inner, entry, staying, clock)
        inner.onEvent = { [weak self] in self?.receive($0) }
    }

    // MARK: Connecting

    /// The start of the app, or the person's "Retry". Unless it is in use, there is only something to try again after a
    /// failure.
    public func connect() {
        if isJoined || staying.answer(needed, lastUse: nil) == .yes { join() } else { sayWhy() }
    }

    public func disconnect() {
        leave()
        inner.disconnect()
    }

    private func leave() {
        turn += 1
        (isJoined, isUp, isRefused, needed) = (false, false, false, .nothing)
        (isWaiting, isAsked) = (false, false)
    }

    public func need(_ need: Need) {
        // Nobody listens any more once the session is shut down, which can still say something at its very end.
        guard !isEnding, !staying.isAway, onEvent != nil else { return }
        guard isUp else {
            guard need != .nothing else { return }
            lastUse = clock.nowMs
            inner.need(need)
            // One that is being made, or made again, needs no help. After a refusal, only a real wish is a new try.
            if !isJoined || isRefused && need != .soon { join() }
            if isJoined, need != .soon { isAsked = true }
            return watch()
        }
        guard need == .soon || need != needed else { return }
        if need != .soon { needed = need }
        lastUse = clock.nowMs
        watch()
    }

    /// Whatever is going on, nobody can see it now.
    public func screen(isAway: Bool) {
        guard isAway != staying.isAway, onEvent != nil else { return }
        staying.isAway = isAway
        if isAway {
            if isJoined { rest() }
        } else if staying.answer(needed, lastUse: nil) == .yes {
            join()
        }
    }

    /// The person turned the live view on or off, or paused it.
    public func stay(isLive: Bool) {
        guard isLive != staying.isLive, onEvent != nil else { return }
        staying.isLive = isLive
        if isLive, !isJoined, staying.answer(needed, lastUse: nil) == .yes { return join() }
        // What was used until now counts from now.
        lastUse = clock.nowMs
        watch()
    }

    private func join() {
        if !isJoined, entry.obstacle != nil { return sayWhy() }
        (isJoined, isRefused) = (true, false)
        inner.connect()
    }

    /// Ends the connection, or the attempts to make one, if nothing changes for a while.
    private func watch() {
        turn += 1
        // Whoever asked for something waits until the server is there, presses Stop or locks the screen.
        guard isJoined, !isRefused, !(isWaiting && isAsked), case .until(let end) = staying.answer(needed, lastUse: lastUse ?? clock.nowMs) else { return }
        let mine = turn
        clock.at(max(end, clock.nowMs + Self.soonMs)) { [weak self] in
            if let self, turn == mine { rest() }
        }
    }

    public func rest() {
        isEnding = true
        defer { isEnding = false }
        let wasUp = isUp
        leave()
        inner.rest()
        if wasUp { entry.rested() }
        tell(.resting)
    }

    /// It can take minutes until it is known that the server is only starting.
    public func stopConnecting() { if isJoined, !isUp { rest() } }

    private func sayWhy() { tell(entry.obstacle.map { .refused($0) } ?? .resting) }

    /// There is no connection, and why. The reason first, so that the bar never says "Offline" in between.
    private func tell(_ state: LinkState) {
        onEvent?(.link(state))
        onEvent?(.connection(up: false))
    }

    // MARK: Between the two

    private func receive(_ event: ServerEvent) {
        guard isJoined else { return }
        switch event {
        case .connection(up: true):
            // The person could not use it before.
            if isWaiting { lastUse = clock.nowMs }
            (isUp, needed, isWaiting, isAsked) = (true, .nothing, false, false)
            watch()
        case .connection(up: false):
            // The inner link goes on trying. A task that was lost counts as a use, but nobody can finish it later than that.
            if isUp, needed == .task { lastUse = clock.nowMs }
            (isUp, needed) = (false, .nothing)
            watch()
        case .link(.waiting(let wait)):
            isWaiting = wait.isForAll
            watch()
        case .link(.tryingAgain) where isWaiting:
            // Such as when the network is gone for a moment. The wait was no idle time.
            isWaiting = false
            lastUse = clock.nowMs
            watch()
        case .link(.refused):
            isRefused = true
            turn += 1
        default: break
        }
        onEvent?(event)
    }

    public func send(track: String, payload: JSONValue) { inner.send(track: track, payload: payload) }
    public func send(_ frame: CapturedFrame) { inner.send(frame) }
    public func send(samples: [Float]) { inner.send(samples: samples) }
    public func drop(_ why: Dropping) { inner.drop(why) }
    public func pace(_ rate: Int?) { inner.pace(rate) }
}
