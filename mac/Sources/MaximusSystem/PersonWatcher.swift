import AppKit
import Carbon.HIToolbox
import MaximusKit

/// Notices the person's own mouse and keyboard in other apps. Reads only which kind of input it was: never which key,
/// except Escape.
@MainActor public final class PersonWatcher {
    public enum Notice: Equatable {
        case used(InputSource)
        case escape
        case nothing
    }

    private var monitors: [Any] = []
    private var secureTimer: Timer?
    private var lastPoint: CGPoint?
    private let onNotice: @MainActor (Notice) -> Void
    private let onPointer: @MainActor (CGPoint) -> Void
    private let onPassword: @MainActor (Bool) -> Void

    public init(
        onNotice: @escaping @MainActor (Notice) -> Void, onPointer: @escaping @MainActor (CGPoint) -> Void,
        onPassword: @escaping @MainActor (Bool) -> Void
    ) {
        self.onNotice = onNotice
        self.onPointer = onPointer
        self.onPassword = onPassword
    }

    public func start() {
        guard monitors.isEmpty else { return }
        let kinds: NSEvent.EventTypeMask = [
            .mouseMoved, .leftMouseDown, .rightMouseDown, .otherMouseDown, .leftMouseDragged, .rightMouseDragged,
            .scrollWheel, .keyDown,
        ]
        // A global monitor sees other apps' events only, so using Maximus's own bar is not a takeover.
        let monitor = NSEvent.addGlobalMonitorForEvents(matching: kinds) { [weak self] event in
            MainActor.assumeIsolated { self?.saw(event) }
        }
        monitors = [monitor].compactMap { $0 }
        secureTimer = Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.onPassword(IsSecureEventInputEnabled()) }
        }
    }

    public func stop() {
        monitors.forEach(NSEvent.removeMonitor)
        monitors = []
        secureTimer?.invalidate()
        secureTimer = nil
    }

    private func saw(_ event: NSEvent) {
        guard let event = event.cgEvent else { return }
        let notice = Self.classify(event, last: lastPoint)
        if event.type != .keyDown, !OwnEvents.isOwn(event) {
            if notice != .nothing || lastPoint == nil { lastPoint = event.location }
            onPointer(event.location)
        }
        if notice != .nothing { onNotice(notice) }
    }

    /// A resting hand can nudge a mouse by a point or two. That is not a takeover.
    static func classify(_ event: CGEvent, last: CGPoint?) -> Notice {
        guard !OwnEvents.isOwn(event) else { return .nothing }
        switch event.type {
        case .keyDown:
            return event.getIntegerValueField(.keyboardEventKeycode) == Int64(kVK_Escape) ? .escape : .used(.key)
        case .mouseMoved:
            guard let last else { return .nothing }
            return hypot(event.location.x - last.x, event.location.y - last.y) > 3 ? .used(.mouse) : .nothing
        default: return .used(.mouse)
        }
    }
}
