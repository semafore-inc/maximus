import AppKit

/// Knows when nobody can see the screen: it is locked or asleep, or another person uses the Mac.
@MainActor final class Away {
    private enum Reason { case locked, asleep, switched }
    private var reasons: Set<Reason> = []
    private let onChange: (Bool) -> Void

    init(
        workspace: NotificationCenter = NSWorkspace.shared.notificationCenter,
        system: NotificationCenter = DistributedNotificationCenter.default(), onChange: @escaping (Bool) -> Void
    ) {
        self.onChange = onChange
        watch(system, "com.apple.screenIsLocked", "com.apple.screenIsUnlocked", .locked)
        watch(workspace, NSWorkspace.screensDidSleepNotification.rawValue, NSWorkspace.screensDidWakeNotification.rawValue, .asleep)
        watch(workspace, NSWorkspace.sessionDidResignActiveNotification.rawValue, NSWorkspace.sessionDidBecomeActiveNotification.rawValue, .switched)
    }

    private func watch(_ center: NotificationCenter, _ begin: String, _ end: String, _ reason: Reason) {
        for (name, isAway) in [(begin, true), (end, false)] {
            center.addObserver(forName: Notification.Name(name), object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.change(reason, isAway) }
            }
        }
    }

    private func change(_ reason: Reason, _ isAway: Bool) {
        let before = reasons.isEmpty
        if isAway { reasons.insert(reason) } else { reasons.remove(reason) }
        if before != reasons.isEmpty { onChange(!reasons.isEmpty) }
    }
}
