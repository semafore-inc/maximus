import CoreGraphics
import Foundation
import MaximusKit

/// Passes on where the person's pointer is, at most 20 times a second and always the place where it came to rest.
///
/// Looking up which window is there takes time, so that only happens for the places that are passed on.
@MainActor final class PointerGate {
    static let everyMs: UInt64 = 50

    private let clock: any SessionClock
    private let isCovered: @MainActor (CGPoint, @escaping @MainActor (Bool) -> Void) -> Void
    private let pass: @MainActor (CGPoint) -> Void
    private var next: CGPoint?
    private var last: UInt64?
    private var isWaiting = false

    init(
        clock: any SessionClock, isCovered: @escaping @MainActor (CGPoint, @escaping @MainActor (Bool) -> Void) -> Void,
        pass: @escaping @MainActor (CGPoint) -> Void
    ) {
        self.clock = clock
        self.isCovered = isCovered
        self.pass = pass
    }

    /// The real one looks at the windows on a queue of its own.
    static func real(_ hidden: HiddenApps, clock: any SessionClock, pass: @escaping @MainActor (CGPoint) -> Void) -> PointerGate {
        let queue = DispatchQueue(label: "maximus.pointer", qos: .userInitiated)
        return PointerGate(
            clock: clock,
            isCovered: { point, answer in
                queue.async {
                    let covered = hidden.areInTheWay(at: point)
                    Task { @MainActor in answer(covered) }
                }
            }, pass: pass)
    }

    func moved(to point: CGPoint) {
        next = point
        guard !isWaiting else { return }
        isWaiting = true
        let now = clock.nowMs
        let due = last.map { max(now, $0 + Self.everyMs) } ?? now
        if due == now { look() } else { clock.at(due) { [weak self] in self?.look() } }
    }

    private func look() {
        guard let point = next else { return isWaiting = false }
        next = nil
        last = clock.nowMs
        isCovered(point) { [weak self] covered in
            guard let self else { return }
            isWaiting = false
            if !covered { pass(point) }
            // It moved on in the meantime.
            if let newer = next { moved(to: newer) }
        }
    }
}
