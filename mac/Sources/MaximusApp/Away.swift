import AppKit
import os

/// Knows when nobody can see the screen: it is locked or asleep, its saver runs, the Mac is about to sleep, or another person
/// uses it.
///
/// Apple documents no notice for a lock, and no way to read it. macOS has both all the same, but what is not documented can
/// change. So Maximus listens, reads, and also goes by what Apple does document: that data is sealed while the Mac is locked.
@MainActor final class Away {
    enum Reason { case locked, sealed, saver, asleep, sleeping, switched }

    /// How macOS calls the notices that are not documented.
    struct Names {
        var locked = "com.apple.screenIsLocked"
        var unlocked = "com.apple.screenIsUnlocked"
        var saverBegan = "com.apple.screensaver.didstart"
        var saverEnded = "com.apple.screensaver.didstop"
    }

    struct Reading {
        /// Nothing if macOS does not say.
        var isLocked: Bool?
        /// Files and passwords that are only there while the Mac is unlocked cannot be read. Not every Mac seals them.
        var isSealed: Bool
    }

    /// How often it is read while no picture comes.
    static let readSeconds = 2.0
    /// Both ways to know of a lock may differ for a moment. After so many readings in a row, one of them does not work.
    static let mostDifferences = 2

    private var reasons: Set<Reason>
    /// What the last reading saw. Only that can end by another one.
    private var seen: Set<Reason>
    private var differences = 0
    private var hasSaid = false
    private let read: () -> Reading
    private let log: (String) -> Void
    private let onChange: (Bool) -> Void
    private var heard: [Heard] = []

    // MARK: Reading

    /// How it is right now. Later, macOS only tells what changes.
    static var now: Set<Reason> {
        reasons(reading, isOnConsole: session?[kCGSessionOnConsoleKey as String] as? Bool, isAsleep: CGDisplayIsAsleep(CGMainDisplayID()) != 0)
    }
    /// Takes about a tenth of a millisecond.
    static var reading: Reading {
        // Without a lock, the key is not there at all.
        Reading(isLocked: session.map { $0["CGSSessionScreenIsLocked"] as? Bool ?? false }, isSealed: !NSApplication.shared.isProtectedDataAvailable)
    }
    private static var session: [String: Any]? { CGSessionCopyCurrentDictionary() as? [String: Any] }

    static func reasons(_ reading: Reading, isOnConsole: Bool?, isAsleep: Bool) -> Set<Reason> {
        let all: [(Reason, Bool)] = [
            (.locked, reading.isLocked ?? false), (.sealed, reading.isSealed), (.switched, !(isOnConsole ?? true)), (.asleep, isAsleep),
        ]
        return Set(all.filter(\.1).map(\.0))
    }

    // MARK: Listening

    /// - Parameters:
    ///   - reasons: those that hold already. The caller knows of them.
    ///   - own: for what macOS tells every app by itself.
    init(
        reasons: Set<Reason> = [], read: @escaping () -> Reading = { Away.reading },
        workspace: NotificationCenter = NSWorkspace.shared.notificationCenter, own: NotificationCenter = .default,
        system: DistributedNotificationCenter = .default(), names: Names = Names(),
        log: @escaping (String) -> Void = { Logger(subsystem: "inc.semafore.maximus", category: "screen").error("\($0, privacy: .public)") },
        onChange: @escaping (Bool) -> Void
    ) {
        self.reasons = reasons
        seen = reasons.intersection([.locked, .sealed])
        (self.read, self.log, self.onChange) = (read, log, onChange)
        listen(system, names.locked) { $0.hear(isLocked: true) }
        listen(system, names.unlocked) { $0.hear(isLocked: false) }
        listen(system, names.saverBegan) { $0.change([.saver], true) }
        listen(system, names.saverEnded) { $0.change([.saver], false) }
        watch(own, .NSApplicationProtectedDataWillBecomeUnavailable, .NSApplicationProtectedDataDidBecomeAvailable, .sealed)
        watch(workspace, NSWorkspace.screensDidSleepNotification, NSWorkspace.screensDidWakeNotification, .asleep)
        // Said before the Mac sleeps, also if its screen was off already.
        watch(workspace, NSWorkspace.willSleepNotification, NSWorkspace.didWakeNotification, .sleeping)
        watch(workspace, NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.sessionDidBecomeActiveNotification, .switched)
        lookNowAndThen()
    }

    /// Maximus is almost never the active app. macOS keeps notices between apps back from all others until they are active again,
    /// unless they ask to hear them at once.
    private func listen(_ center: DistributedNotificationCenter, _ name: String, _ act: @escaping (Away) -> Void) {
        let one = Heard { [weak self] in if let self { act(self) } }
        heard.append(one)
        center.addObserver(one, selector: #selector(Heard.hear), name: Notification.Name(name), object: nil, suspensionBehavior: .deliverImmediately)
    }

    private func watch(_ center: NotificationCenter, _ begin: Notification.Name, _ end: Notification.Name, _ reason: Reason) {
        for (name, isAway) in [(begin, true), (end, false)] {
            center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.change([reason], isAway) }
            }
        }
    }

    private func lookNowAndThen() {
        let timer = Timer(timeInterval: Self.readSeconds, repeats: true) { [weak self] timer in
            guard let self else { return timer.invalidate() }
            MainActor.assumeIsolated { self.look() }
        }
        timer.tolerance = Self.readSeconds / 4
        RunLoop.main.add(timer, forMode: .common)
    }

    // MARK: What counts

    /// Reads whether the screen is locked. A reading that never saw it cannot end what a notice told of: perhaps this macOS no
    /// longer says it there.
    func look() {
        let reading = read()
        take(.sealed, reading.isSealed)
        guard let isLocked = reading.isLocked else { return sayUnreadable() }
        take(.locked, isLocked)
        differences = !isLocked && reasons.contains(.locked) ? differences + 1 : 0
        if differences >= Self.mostDifferences { sayUnreadable() }
    }

    private func take(_ reason: Reason, _ holds: Bool) {
        guard holds || seen.contains(reason) else { return }
        if holds { seen.insert(reason) } else { seen.remove(reason) }
        change([reason], holds)
    }

    private func sayUnreadable() {
        guard !hasSaid else { return }
        hasSaid = true
        log("This macOS does not say whether the screen is locked. Maximus goes by its notices, by sealed data, by the screen saver and by sleep.")
    }

    private func hear(isLocked: Bool) {
        differences = 0
        guard !isLocked else { return change([.locked], true) }
        // An unlocked screen shows no saver, and its end is not always told.
        seen = []
        change([.locked, .sealed, .saver], false)
    }

    private func change(_ these: Set<Reason>, _ isAway: Bool) {
        let before = reasons.isEmpty
        if isAway { reasons.formUnion(these) } else { reasons.subtract(these) }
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
