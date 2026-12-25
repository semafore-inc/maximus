import AppKit

/// Knows when nobody can see the screen: it is locked or asleep, the Mac is about to sleep, or another person uses it.
@MainActor final class Away {
    enum Reason { case locked, asleep, sleeping, switched }
    private var reasons: Set<Reason>
    private let onChange: (Bool) -> Void

    /// How it is right now. Later, macOS only tells what changes.
    static var now: Set<Reason> {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        return reasons(
            isLocked: session?["CGSSessionScreenIsLocked"] as? Bool, isOnConsole: session?[kCGSessionOnConsoleKey as String] as? Bool,
            isAsleep: CGDisplayIsAsleep(CGMainDisplayID()) != 0)
    }
    static func reasons(isLocked: Bool?, isOnConsole: Bool?, isAsleep: Bool) -> Set<Reason> {
        let all: [(Reason, Bool)] = [(.locked, isLocked ?? false), (.switched, !(isOnConsole ?? true)), (.asleep, isAsleep)]
        return Set(all.filter(\.1).map(\.0))
    }

    /// - Parameter reasons: those that hold already. The caller knows of them.
    init(
        reasons: Set<Reason> = [],
        workspace: NotificationCenter = NSWorkspace.shared.notificationCenter,
        system: NotificationCenter = DistributedNotificationCenter.default(), onChange: @escaping (Bool) -> Void
    ) {
        self.reasons = reasons
        self.onChange = onChange
        watch(system, "com.apple.screenIsLocked", "com.apple.screenIsUnlocked", .locked)
        watch(workspace, NSWorkspace.screensDidSleepNotification.rawValue, NSWorkspace.screensDidWakeNotification.rawValue, .asleep)
        // Said before the Mac sleeps, also if its screen was off already.
        watch(workspace, NSWorkspace.willSleepNotification.rawValue, NSWorkspace.didWakeNotification.rawValue, .sleeping)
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
