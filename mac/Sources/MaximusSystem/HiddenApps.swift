import AppKit
import CoreGraphics
import Foundation

/// The apps that the person hid from Maximus. Their windows are left out of the picture, so nothing may be read from,
/// clicked in or typed into them either: a click meant for what the picture shows would land on them instead.
///
/// Read from several threads, and changed as soon as the person changes the list.
public final class HiddenApps: @unchecked Sendable {
    struct Window: Equatable, Sendable { let process: pid_t, frame: CGRect }

    private let lock = NSLock()
    private var bundles: Set<String>
    private var changes = 0
    /// Front to back. Nothing if macOS did not say.
    private let windows: @Sendable () -> [Window]?
    private let bundle: @Sendable (pid_t) -> String?

    init(
        _ bundles: Set<String>, windows: @escaping @Sendable () -> [Window]? = HiddenApps.onScreen,
        bundle: @escaping @Sendable (pid_t) -> String? = { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier }
    ) {
        self.bundles = bundles
        self.windows = windows
        self.bundle = bundle
    }

    var now: Set<String> { lock.withLock { bundles } }
    /// Goes up with every change, so that something read before it can be thrown away.
    var version: Int { lock.withLock { changes } }

    func replace(_ next: Set<String>) {
        lock.withLock {
            bundles = next
            changes += 1
        }
    }

    func contains(_ owner: Owner?) -> Bool { owner?.bundle.map(now.contains) ?? false }

    /// Whether a click there could land on a hidden app instead of on what belongs to `processes`. A hidden window that
    /// lies behind theirs does no harm. Without knowing theirs, any hidden window there counts.
    func areInTheWay(at point: CGPoint, of processes: [pid_t] = []) -> Bool {
        let hidden = now
        guard !hidden.isEmpty else { return false }
        guard let windows = windows() else { return true }
        for window in windows where window.frame.contains(point) {
            if processes.contains(window.process) { return false }
            if bundle(window.process).map(hidden.contains) ?? false { return true }
        }
        return false
    }

    @Sendable static func onScreen() -> [Window]? {
        (CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]])
            .map { $0.compactMap(Window.init) }
    }
}

extension HiddenApps.Window {
    init?(_ info: [String: Any]) {
        guard let process = info[kCGWindowOwnerPID as String] as? pid_t,
            let bounds = info[kCGWindowBounds as String] as? NSDictionary,
            let frame = CGRect(dictionaryRepresentation: bounds)
        else { return nil }
        self.init(process: process, frame: frame)
    }
}
