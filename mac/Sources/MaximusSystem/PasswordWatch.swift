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
    private var activation: (any NSObjectProtocol)?
    private var registration: FocusRegistration?
    /// Goes up whenever another app comes to the front, so that an answer from the one before is dropped.
    private var turn = 0
    private let front: @MainActor () -> pid_t?
    private let register: FocusRegistration.Register
    private let onChange: @MainActor () -> Void

    init(
        front: @escaping @MainActor () -> pid_t? = { NSWorkspace.shared.frontmostApplication?.processIdentifier },
        register: @escaping FocusRegistration.Register = FocusRegistration.real, onChange: @escaping @MainActor () -> Void
    ) {
        self.front = front
        self.register = register
        self.onChange = onChange
    }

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

    /// Accessibility only tells about one app at a time. An app that hangs answers late or never, and Stop needs the main
    /// thread, so the app is asked on another one. Each has its own, so that a hung app does not keep the next one waiting.
    func follow() {
        letGo()
        defer { onChange() }
        guard let app = front(), app != ProcessInfo.processInfo.processIdentifier else { return }
        let mine = turn
        DispatchQueue.global(qos: .userInteractive).async { [register, weak self] in
            let changed: @MainActor @Sendable () -> Void = { [weak self] in if self?.turn == mine { self?.onChange() } }
            guard let made = register(app, changed) else { return }
            Task { @MainActor in
                guard let self, self.turn == mine else { return }
                made.attach()
                self.registration = made
                // The focus may have moved while the app was asked.
                self.onChange()
            }
        }
    }

    private func letGo() {
        turn += 1
        registration?.detach()
        registration = nil
    }
}

/// One app's promise to tell about its focus.
final class FocusRegistration: Sendable {
    /// Waits for the other app, so never call it on the main thread. Nothing if the app does not do this.
    typealias Register = @Sendable (pid_t, @escaping @MainActor @Sendable () -> Void) -> FocusRegistration?

    let attach: @MainActor @Sendable () -> Void
    let detach: @MainActor @Sendable () -> Void

    init(attach: @escaping @MainActor @Sendable () -> Void, detach: @escaping @MainActor @Sendable () -> Void) {
        self.attach = attach
        self.detach = detach
    }

    /// What macOS gives back with each notice.
    private final class Listener: Sendable {
        let changed: @MainActor @Sendable () -> Void
        init(_ changed: @escaping @MainActor @Sendable () -> Void) { self.changed = changed }
    }

    /// It is made on one thread and then used on the main one only.
    private struct Made: @unchecked Sendable {
        let observer: AXObserver
        let listener: Listener
    }

    static let real: Register = { app, changed in
        guard AXIsProcessTrusted() else { return nil }
        var observer: AXObserver?
        let told: AXObserverCallback = { _, _, _, listener in
            guard let listener else { return }
            let changed = Unmanaged<Listener>.fromOpaque(listener).takeUnretainedValue().changed
            // It is only added to the main run loop.
            MainActor.assumeIsolated { changed() }
        }
        guard AXObserverCreate(app, told, &observer) == .success, let observer else { return nil }
        let made = Made(observer: observer, listener: Listener(changed))
        let element = AXUIElementCreateApplication(app)
        AXUIElementSetMessagingTimeout(element, 0.4)
        for name in [kAXFocusedUIElementChangedNotification, kAXFocusedWindowChangedNotification] {
            AXObserverAddNotification(observer, element, name as CFString, Unmanaged.passUnretained(made.listener).toOpaque())
        }
        // Both keep `made`, so the listener lives as long as a notice can come.
        return FocusRegistration(
            attach: { CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(made.observer), .commonModes) },
            detach: { CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(made.observer), .commonModes) })
    }
}
