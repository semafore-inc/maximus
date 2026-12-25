import AppKit
import MaximusKit
import SwiftUI

/// The setup window. The app makes one, asks it at the start whether it is needed, and opens it from the menu.
@MainActor public final class SetupWindow: NSObject, NSWindowDelegate {
    private let host: any SetupHost
    private let store: any ProgressStoring
    private var model: SetupModel?
    private var window: NSWindow?
    private var activation: (any NSObjectProtocol)?

    public init(host: any SetupHost, store: any ProgressStoring = SavedProgress()) {
        self.host = host
        self.store = store
        super.init()
    }

    /// Opens setup if it was never finished, was open when the app quit, or if macOS took away a permission that is in use.
    /// Says whether it did.
    public func openIfNeeded() -> Bool {
        // A permission can go while Maximus runs as well. That is noticed when the person comes back to it.
        activation = activation ?? NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { _ = self?.openForLoss() } }
        guard makeModel().isUnfinished else { return openForLoss() || openForQuestion() }
        show()
        return true
    }

    /// From the menu. Begins at the first page.
    public func open() {
        if window == nil { makeModel().go(to: .welcome) }
        show()
    }

    private func openForLoss() -> Bool {
        guard window == nil, let lost = makeModel().lost() else { return false }
        makeModel().go(to: SetupStep(lost))
        show()
        return true
    }

    private func openForQuestion() -> Bool {
        guard window == nil, makeModel().hasQuestion else { return false }
        makeModel().askAboutView()
        show()
        return true
    }

    private func makeModel() -> SetupModel {
        if let model { return model }
        let model = SetupModel(host: host, store: store, apps: InstalledAppFinder(), place: .now)
        model.onAllowed = { [weak self] in self?.say("\($0.systemName) is allowed") }
        model.onExercise = { [weak self] step in self?.say(step == .stop ? "Practice task ended" : "Your first task is done") }
        model.onFinish = { [weak self] in self?.window?.close() }
        model.onReopen = { Reopening.reopen() }
        self.model = model
        return model
    }

    /// Comes back to the front, because the person was in System Settings or in the practice window.
    private func say(_ words: String) {
        guard window != nil else { return }
        show()
        AccessibilityNotification.Announcement(words).post()
    }

    private func show() {
        let window = window ?? makeWindow()
        self.window = window
        NSApp.activate()
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
    }

    /// During an exercise the person reads here and looks there, so neither window may lie on top of the other.
    public func sit(beside other: NSWindow) {
        guard let window, window.isVisible, let area = (window.screen ?? NSScreen.main)?.visibleFrame else { return }
        let (mine, theirs) = Self.beside(window.frame.size, other.frame.size, in: area)
        window.setFrame(mine, display: true)
        other.setFrameOrigin(theirs.origin)
        window.makeKeyAndOrderFront(nil)
    }

    /// Setup at the left, as narrow as it has to be. On a small screen they overlap by the rest.
    static func beside(_ setup: NSSize, _ other: NSSize, in area: NSRect) -> (NSRect, NSRect) {
        let width = min(setup.width, max(720, area.width - other.width)), height = min(setup.height, area.height)
        let mine = NSRect(x: area.minX, y: area.midY - height / 2, width: width, height: height)
        let theirs = NSRect(
            x: max(area.minX, area.maxX - other.width), y: max(area.minY, area.midY - other.height / 2), width: other.width, height: other.height)
        return (mine, theirs)
    }

    private func makeWindow() -> NSWindow {
        let window = NSWindow(contentViewController: NSHostingController(rootView: SetupView(model: makeModel())))
        window.title = "Set up Maximus"
        window.styleMask = [.titled, .closable, .miniaturizable, .resizable]
        window.isReleasedWhenClosed = false
        window.setContentSize(NSSize(width: 800, height: 690))
        window.delegate = self
        window.center()
        return window
    }

    public func windowWillClose(_ notification: Notification) {
        model?.closed()
        // The next time, everything is read afresh. Its clock ends with it.
        model = nil
        window = nil
    }
}

/// Quits and opens the app again. macOS tells some permissions only to a newly opened app.
enum Reopening {
    /// The paths are arguments and never part of the script, so nothing in them can be run.
    static let script = "while /bin/kill -0 \"$1\" 2>/dev/null; do /bin/sleep 0.1; done; /usr/bin/open \"$2\""

    @MainActor static func reopen() {
        let helper = Process()
        helper.executableURL = URL(fileURLWithPath: "/bin/sh")
        helper.arguments = ["-c", script, "sh", "\(ProcessInfo.processInfo.processIdentifier)", Bundle.main.bundlePath]
        do {
            try helper.run()
            NSApp.terminate(nil)
        } catch {
            let alert = NSAlert()
            alert.messageText = "Maximus could not open itself again"
            alert.informativeText = "Please quit it with Command and Q, and open it again. Setup goes on at this page."
            alert.runModal()
        }
    }
}
