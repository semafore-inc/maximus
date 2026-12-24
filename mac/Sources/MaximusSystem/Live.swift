import AppKit
import CoreGraphics
import MaximusKit
import MaximusRustCore

/// Proof that the person turned on the real computer. Real input cannot be created without one, and only this file can
/// make one, so neither the practice window nor a test can reach the person's mouse and keyboard.
public struct RealInputPermit: Sendable {
    fileprivate init() {}
}

public enum LiveError: Error, Equatable { case notTurnedOn }

/// Joins the real screen, microphone, Accessibility and input to the Rust core.
@MainActor public final class Live {
    public let session: Session
    public let link: TryOutLink
    private let watcher: PersonWatcher

    public init(settings: AppSettings, hidden: @escaping @MainActor () -> Set<String>) throws {
        guard settings.useThisComputer else { throw LiveError.notTurnedOn }
        let core = RustCore(settings: settings.core)
        let clock = SystemClock()
        // Only the main display for now: the contract's display 1.
        let display: @MainActor (Int) -> CGRect? = { $0 == 1 ? CGDisplayBounds(CGMainDisplayID()) : nil }
        let reader = AccessibilityReader(displays: display)
        let link = TryOutLink(reader: reader, clock: clock) {
            guard let point = CGEvent(source: nil)?.location, let area = display(1), area.contains(point) else { return nil }
            return DisplaySpace.point(point, in: area)
        }
        let session = Session(
            core: core, screen: ScreenCapture(hidden: hidden), microphone: Microphone(), targets: reader,
            input: RealInput(permit: RealInputPermit(), reader: reader, displays: display), link: link, clock: clock,
            destination: "this Mac only", speed: settings.actionSpeed)
        link.session = session
        watcher = PersonWatcher(
            onNotice: { [weak session] notice in
                switch notice {
                case .used(let source): session?.personUsed(source)
                case .escape: session?.escape()
                case .nothing: break
                }
            },
            onPointer: { [weak session] point in
                guard let session, session.isCapturing, let area = display(1), area.contains(point),
                    !HiddenApps.cover(point, hidden: hidden())
                else { return }
                session.pointer(at: DisplaySpace.point(point, in: area), display: 1)
            },
            onPassword: { [weak session] focused in session?.passwordField(focused: focused) })
        self.link = link
        self.session = session
    }

    public func start() { watcher.start() }
    public func end() { watcher.stop() }
}

enum HiddenApps {
    /// Whether any window at a point belongs to a hidden app. Not only the first one: the Dock and other tools keep a
    /// clear window over the whole screen.
    @MainActor static func cover(_ point: CGPoint, hidden: Set<String>) -> Bool {
        guard !hidden.isEmpty else { return false }
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return cover(point, list) { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier.map(hidden.contains) ?? false }
    }

    static func cover(_ point: CGPoint, _ windows: [[String: Any]], isHidden: (pid_t) -> Bool) -> Bool {
        windows.contains { window in
            guard let pid = window[kCGWindowOwnerPID as String] as? pid_t,
                let bounds = window[kCGWindowBounds as String] as? NSDictionary,
                let frame = CGRect(dictionaryRepresentation: bounds), frame.contains(point)
            else { return false }
            return isHidden(pid)
        }
    }
}
