/// Finds out whether this Mac plays sound that its microphone may hear, which is everything but headphones.
@MainActor public protocol SoundLooking: AnyObject {
    /// Looks once. That may take a moment, so it must not happen on the main thread.
    func look(_ reply: @escaping @MainActor (_ isAloud: Bool) -> Void)
}

/// Knows whether the Mac's own sound may be in what the microphone hears. A web page could say "yes" to its own purchase, and nothing
/// tells that voice from a person's. As long as nobody knows, the answer is that it may be.
@MainActor final class PlayedSound {
    static let everyMs: UInt64 = 100
    /// From the end of a sound in a program until it is in no microphone any more. Wireless speakers are late.
    static let tailMs: UInt64 = 500
    /// An answer that is older says nothing about now, and nobody knows what was played between two that are further apart. If the
    /// app hangs, the sound of that time comes all at once after it. A shorter time has no room for a word.
    static let lateMs: UInt64 = 300

    private let looker: (any SoundLooking)?
    private let clock: any SessionClock
    /// Called after each look, also if macOS did not answer.
    var onLook: () -> Void = {}
    private var isOn = false
    private var turn = 0
    private var isWaiting = false
    /// When the newest answer was asked for, and the newest one that said so.
    private var knownAt: UInt64?, loudAt: UInt64?

    init(_ looker: (any SoundLooking)?, clock: any SessionClock) { (self.looker, self.clock) = (looker, clock) }

    var isAloud: Bool {
        let now = clock.nowMs
        guard let knownAt, now <= knownAt + Self.lateMs else { return true }
        return loudAt.map { now < $0 + Self.tailMs } ?? false
    }

    /// Whether anything was played since then, as far as anybody knows.
    func wasAloud(since start: UInt64) -> Bool { isAloud || loudAt.map { $0 + Self.tailMs > start } ?? false }

    /// Looks again and again, but only while it matters.
    func watch(_ on: Bool) {
        guard on != isOn else { return }
        isOn = on
        turn += 1
        guard on else { return }
        knownAt = nil
        look(turn)
    }

    private func look(_ turn: Int) {
        guard isOn, turn == self.turn else { return }
        clock.at(clock.nowMs + Self.everyMs) { [weak self] in self?.look(turn) }
        if !isWaiting, let looker {
            isWaiting = true
            let asked = clock.nowMs
            looker.look { [weak self] in self?.answered($0, asked: asked) }
        }
        onLook()
    }

    private func answered(_ isAloud: Bool, asked: UInt64) {
        let isGap = knownAt.map { asked > $0 + Self.lateMs } ?? false
        (isWaiting, knownAt) = (false, asked)
        // Until now, because it may have gone on since the question.
        if isAloud || isGap { loudAt = clock.nowMs }
        if isOn { onLook() }
    }
}
