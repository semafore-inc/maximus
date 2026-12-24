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
    private let events: any EventPosting
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "maximus.input", qos: .userInteractive)
    private var round = 0
    private var heldKeys: [CGKeyCode] = []
    private var heldButtons: [MouseButton: CGPoint] = [:]

    public init(events: any EventPosting) { self.events = events }

    /// `isStillRight` is asked just before the first step, off the main thread. `mayGoOn` is asked before every later
    /// one that presses or types, because the focus can move to another field half way through a sentence. `last` comes
    /// after the final step, and like a step it never happens once `cut` has returned.
    public func run(
        _ steps: [InputStep], if isStillRight: @escaping @Sendable () -> Bool,
        while mayGoOn: @escaping @Sendable () -> Bool = { true },
        last: @escaping @Sendable () -> Void = {},
        done: @escaping @Sendable (InputRunner.End) -> Void
    ) {
        let started = lock.withLock { round }
        queue.async { [self] in
            guard isStillRight() else { return done(.changed) }
            var sent = 0
            for step in steps {
                if case .wait(let ms) = step {
                    usleep(UInt32(ms) * 1000)
                    continue
                }
                if sent > 0, step.needsFocus, !mayGoOn() {
                    if lock.withLock({ round == started }) { cut() }
                    return done(.cut(partial: true))
                }
                if send(step, started) {
                    sent += 1
                } else {
                    return done(.cut(partial: sent > 0))
                }
            }
            lock.withLock { if round == started { last() } }
            done(.finished)
        }
    }

    public enum End: Sendable, Equatable { case finished, changed, cut(partial: Bool) }

    /// Ends every run and lets go of whatever is held down.
    public func cut() {
        lock.withLock {
            round += 1
            for (button, point) in heldButtons { events.post(.release(button, point, clicks: 1)) }
            for key in heldKeys { events.post(.keyUp(key, [])) }
            heldButtons = [:]
            heldKeys = []
        }
    }

    private func send(_ step: InputStep, _ started: Int) -> Bool {
        lock.withLock {
            guard round == started else { return false }
            events.post(step)
            switch step {
            case .press(let button, let point, _): heldButtons[button] = point
            case .drag(let point): heldButtons[.left] = point
            case .release(let button, _, _): heldButtons[button] = nil
            case .keyDown(let key, _): heldKeys.append(key)
            case .keyUp(let key, _): heldKeys.removeAll { $0 == key }
            case .text, .scroll, .wait, .move: break
            }
            return true
        }
    }
}

extension InputStep {
    /// Goes to whatever has the keyboard.
    var needsFocus: Bool {
        switch self {
        case .text, .keyDown: true
        default: false
        }
    }
}
