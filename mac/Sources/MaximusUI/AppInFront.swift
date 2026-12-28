import AppKit

/// Whether Maximus is the app in front, and how the app before it comes back there. Opened from the Finder or after its
/// settings were closed, Maximus stays in front without a window of its own, and every key would go to it.
@MainActor public struct AppInFront {
    let isMaximus: () -> Bool
    /// False if there is no other app to bring back.
    let handBack: () -> Bool
    /// The person's own finger is still on Return.
    let isReturnDown: @Sendable () -> Bool

    /// Knows no other app and brings none back. For tests.
    public static let none = AppInFront(isMaximus: { false }, handBack: { false }, isReturnDown: { false })

    public static func real() -> AppInFront {
        let last = LastApp()
        return AppInFront(
            isMaximus: { NSApp?.isActive ?? false },
            handBack: {
                guard let app = next(last: last.process, isUsable: isUsable, below: windowOwners()).flatMap(NSRunningApplication.init) else { return false }
                NSApp.yieldActivation(to: app)
                return app.activate(from: .current)
            },
            isReturnDown: { [CGKeyCode(36), 76].contains { CGEventSource.keyState(.hidSystemState, key: $0) } })
    }

    /// The app that the person used last, or else the one whose window is on top.
    static func next(last: pid_t?, isUsable: (pid_t) -> Bool, below: @autoclosure () -> [pid_t]) -> pid_t? {
        if let last, isUsable(last) { return last }
        return below().first(where: isUsable)
    }

    private static func isUsable(_ process: pid_t) -> Bool {
        guard process != ProcessInfo.processInfo.processIdentifier, let app = NSRunningApplication(processIdentifier: process) else { return false }
        return !app.isTerminated && !app.isHidden && app.activationPolicy == .regular
    }

    /// From the front to the back. macOS tells whose windows they are without any permission.
    private static func windowOwners() -> [pid_t] {
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return list.filter { $0[kCGWindowLayer as String] as? Int == 0 }.compactMap { $0[kCGWindowOwnerPID as String] as? pid_t }
    }
}

/// Remembers the last app in front that was not Maximus. Lives as long as the app.
@MainActor private final class LastApp {
    private(set) var process: pid_t?
    private var observer: (any NSObjectProtocol)?

    init() {
        note()
        observer = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.note() } }
    }

    private func note() {
        let app = NSWorkspace.shared.frontmostApplication?.processIdentifier
        if app != ProcessInfo.processInfo.processIdentifier { process = app ?? process }
    }
}
