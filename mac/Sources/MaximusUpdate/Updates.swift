import AppKit
import MaximusKit
import Sparkle

/// Looks for new versions and installs them, with Sparkle. The person presses a button for every update.
///
/// Sparkle checks our own signature on the list of versions and on the download, and Apple's on the app, before it changes
/// anything. This class only decides when. A copy that was not signed by us has no key for that, so it never looks.
@MainActor public final class Updates: NSObject {
    public static let page = URL(string: "https://github.com/semafore-inc/maximus/releases")

    private let timing: UpdateTiming
    private var controller: SPUStandardUpdaterController?
    private var hasStarted = false
    private var activation: (any NSObjectProtocol)?

    /// `doing` is asked again whenever it matters.
    public init(bundle: Bundle = .main, clock: any SessionClock = SystemClock(), doing: @escaping () -> Doing) {
        timing = UpdateTiming(clock: clock, doing: doing)
        super.init()
        guard Self.isPossible(bundle.infoDictionary ?? [:]) else { return }
        controller = SPUStandardUpdaterController(startingUpdater: false, updaterDelegate: self, userDriverDelegate: self)
    }

    static func isPossible(_ info: [String: Any]) -> Bool {
        let feed = info["SUFeedURL"] as? String ?? "", key = info["SUPublicEDKey"] as? String ?? ""
        return feed.hasPrefix("https://") && !key.isEmpty
    }

    /// Nothing if this copy cannot update itself.
    public var looksDaily: Bool? {
        get { controller?.updater.automaticallyChecksForUpdates }
        set { if let newValue { controller?.updater.automaticallyChecksForUpdates = newValue } }
    }

    /// Only once the person has finished setup, so that no window gets in its way.
    public func start() {
        guard !hasStarted, let controller else { return }
        hasStarted = true
        controller.startUpdater()
    }

    /// The person asked.
    public func check() {
        guard let controller else { return explain() }
        start()
        controller.checkForUpdates(nil)
    }

    private func explain() {
        let alert = NSAlert()
        alert.messageText = "This copy does not update itself"
        alert.informativeText = "It was built for trying out and has no signature. You find the released versions on the project's page."
        alert.addButton(withTitle: "Open the page")
        alert.addButton(withTitle: "Close")
        if alert.runModal() == .alertFirstButtonReturn, let page = Self.page { NSWorkspace.shared.open(page) }
    }

    /// After the task, and not on top of another app that the person is using.
    private func showLater() {
        timing.whenQuiet { [weak self] in
            guard let self else { return }
            if NSApp.isActive { return check() }
            guard activation == nil else { return }
            activation = NotificationCenter.default.addObserver(
                forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self, let activation = self.activation else { return }
                    NotificationCenter.default.removeObserver(activation)
                    self.activation = nil
                    // The person may have come back for the next task.
                    self.showLater()
                }
            }
        }
    }
}

extension Updates: SPUUpdaterDelegate {
    public func updater(
        _ updater: SPUUpdater, shouldPostponeRelaunchForUpdate item: SUAppcastItem,
        untilInvokingBlock installHandler: @escaping () -> Void
    ) -> Bool {
        timing.whenQuiet(installHandler)
        return true
    }
}

extension Updates: @preconcurrency SPUStandardUserDriverDelegate {
    public var supportsGentleScheduledUpdateReminders: Bool { true }

    /// Never by itself. Sparkle would wait until the app comes to the front and then show it without asking again, also
    /// in the middle of a task.
    public func standardUserDriverShouldHandleShowingScheduledUpdate(
        _ update: SUAppcastItem, andInImmediateFocus immediateFocus: Bool
    ) -> Bool { false }

    public func standardUserDriverWillHandleShowingUpdate(
        _ handleShowingUpdate: Bool, forUpdate update: SUAppcastItem, state: SPUUserUpdateState
    ) { if !handleShowingUpdate { showLater() } }
}
