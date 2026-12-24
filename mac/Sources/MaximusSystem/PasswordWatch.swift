import AppKit
import ApplicationServices
import Carbon.HIToolbox

/// Notices as soon as it can that a password is being typed: when macOS hides the keys, or when a password field has the
/// keyboard. macOS only tells about a new focus. Nothing is told when it begins to hide keys, so there is a poll as well.
@MainActor final class PasswordWatch {
    private let isSecureInputOn: @MainActor () -> Bool
    /// Asks the other app, which can take a moment, so it answers later.
    private let isPasswordFocused: @MainActor (@escaping @MainActor (Bool?) -> Void) -> Void
    private let onPassword: @MainActor (Bool) -> Void
    private var isAsking = false
    private var asksAgain = false
    private var turn = 0

    init(
        isSecureInputOn: @escaping @MainActor () -> Bool,
        isPasswordFocused: @escaping @MainActor (@escaping @MainActor (Bool?) -> Void) -> Void,
        onPassword: @escaping @MainActor (Bool) -> Void
    ) {
        self.isSecureInputOn = isSecureInputOn
        self.isPasswordFocused = isPasswordFocused
        self.onPassword = onPassword
    }

    /// The real one. The other app is asked on `queue`.
    static func real(_ finder: ControlFinder, onPassword: @escaping @MainActor (Bool) -> Void) -> PasswordWatch {
        let queue = DispatchQueue(label: "maximus.password", qos: .userInteractive)
        return PasswordWatch(
            isSecureInputOn: { IsSecureEventInputEnabled() },
            isPasswordFocused: { answer in
                queue.async {
                    let found = isPassword(finder)
                    Task { @MainActor in answer(found) }
                }
            }, onPassword: onPassword)
    }

    /// Nothing when the app did not answer.
    nonisolated static func isPassword(_ finder: ControlFinder) -> Bool? {
        // Without the permission there will never be an answer. Then what macOS says has to do.
        guard finder.isAllowed() else { return false }
        guard let focused = try? finder.focused() as Element?? else { return nil }
        guard let focused else { return false }
        guard let kind = try? focused.read(kAXSubroleAttribute) as Any?? else { return nil }
        return kind as? String == "AXSecureTextField"
    }

    /// Called for every notice, and by the poll.
    func look(isPoll: Bool = false) {
        // Known at once, so nothing waits for the other app.
        if isSecureInputOn() { onPassword(true) }
        guard !isAsking else {
            // The poll comes back by itself. If it counted, a slow app would never get an answer in.
            if !isPoll { asksAgain = true }
            return
        }
        isAsking = true
        let mine = turn
        isPasswordFocused { [weak self] found in
            guard let self, turn == mine else { return }
            isAsking = false
            if found == true || isSecureInputOn() {
                onPassword(true)
            } else if found == false, !asksAgain {
                // Without an answer everything stays as it was.
                onPassword(false)
            }
            // The focus moved while the app was asked, so that answer may be about the field before.
            if asksAgain {
                asksAgain = false
                look()
            }
        }
    }

    func stop() {
        turn += 1
        (isAsking, asksAgain) = (false, false)
    }
}

/// Tells when another control or another app gets the keyboard. It reads nothing itself.
@MainActor final class FocusNotices {
    private var observer: AXObserver?
    private var activation: (any NSObjectProtocol)?
    private let onChange: @MainActor () -> Void

    init(onChange: @escaping @MainActor () -> Void) { self.onChange = onChange }

    func start() {
        guard activation == nil else { return }
        activation = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.follow() }
        }
        follow()
    }

    func stop() {
        activation.map(NSWorkspace.shared.notificationCenter.removeObserver)
        activation = nil
        letGo()
    }

    /// Accessibility only tells about one app at a time.
    private func follow() {
        letGo()
        defer { onChange() }
        guard let app = NSWorkspace.shared.frontmostApplication?.processIdentifier, app != ProcessInfo.processInfo.processIdentifier,
            AXIsProcessTrusted()
        else { return }
        var made: AXObserver?
        let told: AXObserverCallback = { _, _, _, me in
            guard let me else { return }
            let notices = Unmanaged<FocusNotices>.fromOpaque(me).takeUnretainedValue()
            // It is only added to the main run loop.
            MainActor.assumeIsolated { notices.onChange() }
        }
        guard AXObserverCreate(app, told, &made) == .success, let made else { return }
        let element = AXUIElementCreateApplication(app)
        AXUIElementSetMessagingTimeout(element, 0.1)
        let me = Unmanaged.passUnretained(self).toOpaque()
        for name in [kAXFocusedUIElementChangedNotification, kAXFocusedWindowChangedNotification] {
            AXObserverAddNotification(made, element, name as CFString, me)
        }
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(made), .commonModes)
        observer = made
    }

    private func letGo() {
        if let observer { CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .commonModes) }
        observer = nil
    }
}
