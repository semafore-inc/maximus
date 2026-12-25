import AppKit

/// Knows when nobody can see the screen: it is locked or asleep, the Mac is about to sleep, or another person uses it.
///
/// Apple documents no notice for a lock. macOS sends one all the same, but a name that is not documented can change. So the
/// state is also read, now and then and before every picture.
@MainActor final class Away {
    enum Reason { case locked, asleep, sleeping, switched }
    /// How the notices about a lock are called.
    struct LockNames {
        var begin = "com.apple.screenIsLocked"
        var end = "com.apple.screenIsUnlocked"
    }
    /// How often the lock is read while no picture comes.
    static let readSeconds = 2.0

    private var reasons: Set<Reason>
    /// The last reading said that the screen is locked. Only then can another one say that it no longer is.
    private var hasReadLock: Bool
    private let isLocked: () -> Bool
    private let onChange: (Bool) -> Void
    private var heard: [Heard] = []
    private var timer: Timer?

    /// How it is right now. Later, macOS only tells what changes.
    static var now: Set<Reason> {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        return reasons(
            isLocked: session?[lockKey] as? Bool, isOnConsole: session?[kCGSessionOnConsoleKey as String] as? Bool,
            isAsleep: CGDisplayIsAsleep(CGMainDisplayID()) != 0)
    }
    private static let lockKey = "CGSSessionScreenIsLocked"
    /// Takes about a tenth of a millisecond.
    static func readLock() -> Bool { (CGSessionCopyCurrentDictionary() as? [String: Any])?[lockKey] as? Bool ?? false }

    static func reasons(isLocked: Bool?, isOnConsole: Bool?, isAsleep: Bool) -> Set<Reason> {
        let all: [(Reason, Bool)] = [(.locked, isLocked ?? false), (.switched, !(isOnConsole ?? true)), (.asleep, isAsleep)]
        return Set(all.filter(\.1).map(\.0))
    }

    /// - Parameter reasons: those that hold already. The caller knows of them.
    init(
        reasons: Set<Reason> = [], isLocked: @escaping () -> Bool = { Away.readLock() },
        workspace: NotificationCenter = NSWorkspace.shared.notificationCenter,
        system: DistributedNotificationCenter = .default(), names: LockNames = LockNames(), onChange: @escaping (Bool) -> Void
    ) {
        self.reasons = reasons
        hasReadLock = reasons.contains(.locked)
        self.isLocked = isLocked
        self.onChange = onChange
        // Maximus is almost never the active app. macOS keeps such notices back from all others until they are active again,
        // unless they ask to hear them at once.
        for (name, isAway) in [(names.begin, true), (names.end, false)] {
            let heard = Heard { [weak self] in self?.hear(isLocked: isAway) }
            self.heard.append(heard)
            system.addObserver(
                heard, selector: #selector(Heard.hear), name: Notification.Name(name), object: nil, suspensionBehavior: .deliverImmediately)
        }
        watch(workspace, NSWorkspace.screensDidSleepNotification, NSWorkspace.screensDidWakeNotification, .asleep)
        // Said before the Mac sleeps, also if its screen was off already.
        watch(workspace, NSWorkspace.willSleepNotification, NSWorkspace.didWakeNotification, .sleeping)
        watch(workspace, NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.sessionDidBecomeActiveNotification, .switched)
        let timer = Timer(timeInterval: Self.readSeconds, repeats: true) { [weak self] timer in
            guard let self else { return timer.invalidate() }
            MainActor.assumeIsolated { self.look() }
        }
        timer.tolerance = Self.readSeconds / 4
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    /// Reads whether the screen is locked. A reading that never saw the lock cannot end one that a notice told of: perhaps this
    /// macOS no longer says it there.
    func look() {
        let isLocked = isLocked()
        defer { hasReadLock = isLocked }
        if isLocked || hasReadLock { change(.locked, isLocked) }
    }

    private func hear(isLocked: Bool) {
        if !isLocked { hasReadLock = false }
        change(.locked, isLocked)
    }

    private func watch(_ center: NotificationCenter, _ begin: Notification.Name, _ end: Notification.Name, _ reason: Reason) {
        for (name, isAway) in [(begin, true), (end, false)] {
            center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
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

/// Only this kind of observer can ask to hear a notice at once. macOS calls it on the main thread.
@MainActor private final class Heard: NSObject {
    private let act: () -> Void
    init(_ act: @escaping () -> Void) { self.act = act }
    deinit { DistributedNotificationCenter.default().removeObserver(self) }
    @objc func hear() { act() }
}
