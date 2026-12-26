import AppKit
import MaximusKit

/// Which app was in front when a picture was taken. A step that was chosen from that picture must not land in another app
/// that came forward since.
@MainActor final class FrontApps {
    /// Right after a change, a picture can show either app. Then nothing is said, because a wrong name would end every step.
    static let unsureMs: UInt64 = 500
    private static let most = 50

    private let now: () -> UInt64
    private let front: () -> String?
    private var changes: [(at: UInt64, bundle: String?)] = []
    private var observer: (any NSObjectProtocol)?

    /// - Parameter front: the bundle of the app in front, and nothing for Maximus itself.
    init(now: @escaping () -> UInt64 = { SystemClock.now }, front: @escaping () -> String? = FrontApps.current) {
        (self.now, self.front) = (now, front)
    }

    nonisolated static func current() -> String? {
        let app = NSWorkspace.shared.frontmostApplication
        return app?.processIdentifier == ProcessInfo.processInfo.processIdentifier ? nil : app?.bundleIdentifier
    }

    func start() {
        guard observer == nil else { return }
        changes = [(now(), front())]
        observer = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.changed() } }
    }

    func stop() {
        observer.map(NSWorkspace.shared.notificationCenter.removeObserver)
        observer = nil
        changes = []
    }

    func changed() { changes = (changes + [(now(), front())]).suffix(Self.most) }

    /// Without a time, the one in front now.
    func bundle(at time: UInt64?) -> String? {
        guard let time else { return front() }
        let isUnsure = changes.dropFirst().contains { max($0.at, time) - min($0.at, time) < Self.unsureMs }
        return isUnsure ? nil : changes.last { $0.at <= time }?.bundle
    }
}
