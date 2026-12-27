import Foundation

/// How long work waits for the person. Every such time is here and nowhere else.
public enum PauseTimes {
    /// After a small move of the pointer, or a scroll. The core carries on this long after it heard of the person last.
    public static let afterPointerMs: UInt64 = 750
    /// After typing, a click or a drag in another app. They are in the middle of something, and a pause between two words is not its end.
    public static let afterWorkMs: UInt64 = 2500
    /// After the last key in the bar's field, once the field is empty. Whoever deleted their words often writes others.
    public static let afterDraftMs: UInt64 = 1500
    /// How often the core is told again while a longer wait lasts. Less than `afterPointerMs`, so the core never goes on in between.
    static let againMs: UInt64 = 500
}

/// What the person did in another app. Never which key or where.
public enum PersonAct: Sendable, Equatable {
    /// Moved the pointer or scrolled.
    case pointer
    /// Pressed a button of the mouse, or dragged.
    case click
    case typing

    var source: InputSource { self == .typing ? .key : .mouse }
    var waitMs: UInt64 { self == .pointer ? PauseTimes.afterPointerMs : PauseTimes.afterWorkMs }
}

/// Keeps work waiting for as long as fits what the person does, and keeps key and text steps waiting while they write to
/// Maximus.
///
/// The core holds every step for `afterPointerMs` after it was told of the person's input. For a longer wait it is told
/// again in time, so it needs no rule of its own. A click needs no keyboard, so only a key or text step that is due makes a
/// draft count as input.
@MainActor final class PersonPause {
    private let clock: any SessionClock
    private let tell: @MainActor (InputSource) -> Void
    /// Work waits at least until then.
    private var until: UInt64 = 0
    private var toldAt: UInt64 = 0
    private var source = InputSource.mouse
    private var hasDraft = false
    private var lastKeyAt: UInt64?
    /// A step that needs the keyboard came while the person was writing.
    private var keysWait = false
    /// The person pressed Resume over their draft, so it holds nothing until they write again.
    private var isLetGo = false
    private var isTimed = false

    init(clock: any SessionClock, tell: @escaping @MainActor (InputSource) -> Void) {
        self.clock = clock
        self.tell = tell
    }

    /// Whether the person has words in the bar's field, or has just had some.
    var isWriting: Bool {
        guard !isLetGo else { return false }
        return hasDraft || lastKeyAt.map { clock.nowMs < $0 + PauseTimes.afterDraftMs } ?? false
    }

    /// The person's own mouse or keyboard in another app.
    func used(_ act: PersonAct) {
        source = act.source
        until = max(until, clock.nowMs + act.waitMs)
        say()
    }

    /// The bar's field changed.
    func draft(isEmpty: Bool) {
        hasDraft = !isEmpty
        lastKeyAt = clock.nowMs
        isLetGo = false
    }

    /// The words left the field as a request, so nothing is being written any more.
    func sent() {
        (hasDraft, lastKeyAt, keysWait) = (false, nil, false)
    }

    /// The person wants work to go on now.
    func carryOn() {
        (isLetGo, keysWait, until) = (true, false, 0)
    }

    /// A step that needs the keyboard is due. True if it has to wait: the core then hears that the person is busy.
    func holdsKeys() -> Bool {
        guard isWriting else { return false }
        (keysWait, source) = (true, .key)
        say()
        return true
    }

    private var needsMore: Bool { (keysWait && isWriting) || until > toldAt + PauseTimes.afterPointerMs }

    private func say() {
        toldAt = clock.nowMs
        tell(source)
        keepOn()
    }

    /// One wake-up at a time, however much the person does.
    private func keepOn() {
        guard !isTimed, needsMore else { return }
        isTimed = true
        let next = toldAt + PauseTimes.againMs
        // The last one comes exactly so early that the core goes on when the wait ends.
        let last = keysWait && isWriting ? next : min(next, until - PauseTimes.afterPointerMs)
        clock.at(max(last, clock.nowMs)) { [weak self] in
            guard let self else { return }
            isTimed = false
            if needsMore { say() } else { keysWait = false }
        }
    }
}
