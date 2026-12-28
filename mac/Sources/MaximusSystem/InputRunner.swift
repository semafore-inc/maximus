import CoreGraphics
import Foundation
import MaximusKit

/// Sends one step to the computer. `RealEvents` does; tests use a list.
public protocol EventPosting: Sendable {
    func post(_ step: InputStep)
}

/// Runs steps one by one, and can be cut off at any moment.
///
/// Every step is sent while holding a lock, and `cut` takes the same lock. So once `cut` returns, nothing from an
/// earlier run is sent, even if it was half way through.
public final class InputRunner: @unchecked Sendable {
    /// A mouse button that is down.
    private struct Held {
        let button: MouseButton
        let start: CGPoint
        let clicks: Int
        let isDrag: Bool
        /// Before that it is only a press, whatever was meant to follow. Apps wait for a few points as well.
        var hasMoved = false
        static let smallestDrag = 5.0
    }

    private let events: any EventPosting
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "maximus.input", qos: .userInteractive)
    private var round = 0
    private var heldKeys: [CGKeyCode] = []
    private var held: Held?
    /// What to do about a button that is down when the run is cut.
    private var retreat = Retreat()
    private var away = CGPoint.zero

    public init(events: any EventPosting) { self.events = events }

    /// How to let go of a button without finishing what it began.
    struct Retreat: Sendable {
        /// Where a press is let go instead of on its control. Asked before the first step, because it takes a moment.
        var away: @Sendable (CGPoint) -> CGPoint = { _ in .zero }
        /// What is under the start could react to a click, so a drag that has moved must not end there either.
        var startIsClickable = false
        /// Asked before Escape calls off a drag. It could also reach a password window that just opened, and close it.
        var mayEscape: @Sendable () -> Bool = { true }
    }

    /// `isStillRight` is asked just before the first step, off the main thread. `mayGoOn` is asked before every later
    /// one that presses, types, scrolls or drops, because the focus or a window can change half way. `last` comes after the final
    /// step, and like a step it never happens once `cut` has returned. `done` also gets the time from which a picture can show
    /// all that the steps did.
    func run(
        _ steps: [InputStep], if isStillRight: @escaping @Sendable () -> Bool,
        while mayGoOn: @escaping @Sendable (InputStep) -> Bool = { _ in true }, retreat: Retreat = Retreat(),
        last: @escaping @Sendable () -> Void = {},
        done: @escaping @Sendable (InputRunner.End, UInt64) -> Void
    ) {
        let started = lock.withLock { round }
        let isDrag = steps.contains { if case .drag = $0 { true } else { false } }
        queue.async { [self] in
            guard isStillRight() else { return done(.changed, SystemClock.now) }
            let start = steps.lazy.compactMap { if case .press(_, let point, _) = $0 { point } else { nil } }.first
            let away = start.map(retreat.away) ?? .zero
            lock.withLock { if round == started { (self.retreat, self.away) = (retreat, away) } }
            var sent = 0
            // An app reacts when a key goes down, and may be done before it comes up.
            var keyAt: UInt64?
            func end(_ end: End) { done(end, keyAt ?? SystemClock.now) }
            // A modifier and its key are one press, so nothing is looked at in between.
            var isMidShortcut = false
            for step in steps {
                if case .wait(let ms) = step {
                    usleep(UInt32(ms) * 1000)
                    continue
                }
                if sent > 0, !isMidShortcut, step.doesSomething(inDrag: isDrag), !mayGoOn(step) {
                    cut(only: started)
                    return end(.cut(partial: true))
                }
                let now = SystemClock.now
                if send(step, started, isDrag) {
                    sent += 1
                    isMidShortcut = step.holdsModifier
                    if step.isKeyPress { keyAt = now }
                } else {
                    return end(.cut(partial: sent > 0))
                }
            }
            lock.withLock { if round == started { last() } }
            end(.finished)
        }
    }

    public enum End: Sendable, Equatable { case finished, changed, cut(partial: Bool) }

    /// Ends every run and lets go of whatever is held down, without finishing a click or a drag.
    public func cut() { lock.withLock { letGo() } }

    private func cut(only started: Int) {
        lock.withLock { if round == started { letGo() } }
    }

    private func letGo() {
        round += 1
        if let held { held.hasMoved && !retreat.startIsClickable ? takeBack(held) : letGoElsewhere(held) }
        // The last one first, so that a modifier comes up after its key.
        for key in heldKeys.reversed() { events.post(.keyUp(key, [])) }
        held = nil
        heldKeys = []
    }

    /// Escape ends a drag between windows. Apps that do not know it get their thing back where it was.
    private func takeBack(_ held: Held) {
        escape()
        events.post(.drag(held.start))
        events.post(.release(held.button, held.start, clicks: held.clicks))
    }

    /// A button only counts as pressed if the mouse comes up on it.
    private func letGoElsewhere(_ held: Held) {
        events.post(held.button == .left ? .drag(away) : .rightDrag(away))
        if held.hasMoved { escape() }
        events.post(.release(held.button, away, clicks: held.clicks))
        events.post(.move(held.start))
    }

    private func escape() {
        guard retreat.mayEscape() else { return }
        events.post(.keyDown(InputPlan.escape, []))
        events.post(.keyUp(InputPlan.escape, []))
    }

    private func send(_ step: InputStep, _ started: Int, _ isDrag: Bool) -> Bool {
        lock.withLock {
            guard round == started else { return false }
            events.post(step)
            switch step {
            case .press(let button, let point, let clicks):
                held = Held(button: button, start: point, clicks: clicks, isDrag: isDrag)
            case .release: held = nil
            case .keyDown(let key, _): heldKeys.append(key)
            case .keyUp(let key, _): heldKeys.removeAll { $0 == key }
            case .drag(let point), .rightDrag(let point):
                if let held, held.isDrag, hypot(point.x - held.start.x, point.y - held.start.y) >= Held.smallestDrag { self.held?.hasMoved = true }
            case .text, .stroke, .scroll, .wait, .move: break
            }
            return true
        }
    }
}

extension InputStep {
    /// Types, presses, scrolls or drops something, so the world is looked at once more before it.
    func doesSomething(inDrag isDrag: Bool) -> Bool {
        switch self {
        case .text, .stroke, .keyDown, .press, .scroll: true
        case .release: isDrag
        default: false
        }
    }

    /// Holds a modifier down for the key that follows.
    var holdsModifier: Bool { if case .keyDown(let key, _) = self { KeyNames.modifierKeys.contains { $0.code == key } } else { false } }

    /// Presses a key, also for text.
    var isKeyPress: Bool {
        switch self {
        case .text, .stroke, .keyDown: true
        default: false
        }
    }
}
