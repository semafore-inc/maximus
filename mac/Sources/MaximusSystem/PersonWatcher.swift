import AppKit
import Carbon.HIToolbox
import MaximusKit

/// Notices the person's own mouse and keyboard in other apps. Reads only which kind of input it was: never which key,
/// except Escape.
@MainActor public final class PersonWatcher {
    public enum Notice: Equatable {
        case used(PersonAct)
        case escape
        case nothing
    }

    private var monitors: [Any] = []
    private var poll: Timer?
    private var lastPoint: CGPoint?
    private let onNotice: @MainActor (Notice) -> Void
    private let onPointer: @MainActor (CGPoint) -> Void
    private let password: PasswordWatch
    /// Called whenever a window may have come to the front.
    private let onLook: @MainActor () -> Void
    private let focus: FocusNotices

    init(
        password: PasswordWatch, onNotice: @escaping @MainActor (Notice) -> Void, onPointer: @escaping @MainActor (CGPoint) -> Void,
        onLook: @escaping @MainActor () -> Void = {}
    ) {
        self.onNotice = onNotice
        self.onPointer = onPointer
        self.password = password
        self.onLook = onLook
        focus = FocusNotices {
            password.look()
            onLook()
        }
    }

    public func start() {
        guard monitors.isEmpty else { return }
        let kinds: NSEvent.EventTypeMask = [
            .mouseMoved, .leftMouseDown, .rightMouseDown, .otherMouseDown, .leftMouseDragged, .rightMouseDragged,
            .scrollWheel, .keyDown,
        ]
        // A global monitor sees other apps' events only, so using Maximus's own bar is not a takeover.
        let monitor = NSEvent.addGlobalMonitorForEvents(matching: kinds) { [weak self] event in
            MainActor.assumeIsolated { event.cgEvent.map { self?.saw($0) } }
        }
        monitors = [monitor].compactMap { $0 }
        focus.start()
        // Only in case a notice does not come: some apps never send one.
        let poll = Timer(timeInterval: 0.2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.password.look(isPoll: true)
                self?.onLook()
            }
        }
        RunLoop.main.add(poll, forMode: .common)
        self.poll = poll
    }

    public func stop() {
        monitors.forEach(NSEvent.removeMonitor)
        monitors = []
        focus.stop()
        password.stop()
        poll?.invalidate()
        poll = nil
    }

    func saw(_ event: CGEvent) {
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
            return event.getIntegerValueField(.keyboardEventKeycode) == Int64(kVK_Escape) ? .escape : .used(.typing)
        case .mouseMoved:
            guard let last else { return .nothing }
            return hypot(event.location.x - last.x, event.location.y - last.y) > 3 ? .used(.pointer) : .nothing
        // Someone who scrolls is reading. A press or a drag is the middle of something.
        case .scrollWheel: return .used(.pointer)
        default: return .used(.click)
        }
    }
}
