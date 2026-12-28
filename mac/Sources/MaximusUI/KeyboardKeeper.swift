import AppKit
import MaximusKit

/// Keeps `OwnKeyboard` in step with the windows, and lets the bar go of the keyboard before Maximus types.
@MainActor public final class KeyboardKeeper {
    public let keyboard = OwnKeyboard()
    private var observers: [any NSObjectProtocol] = []
    private let windows: @MainActor () -> [NSWindow]
    private let front: AppInFront

    public init(front: AppInFront = .none, windows: @escaping @MainActor () -> [NSWindow] = { NSApp?.windows ?? [] }) {
        (self.windows, self.front) = (windows, front)
        keyboard.onGiveUp = { [weak self] in self?.giveUp() }
        keyboard.isInFront = front.isMaximus
        keyboard.isReturnDown = front.isReturnDown
        let centre = NotificationCenter.default
        // Told on the main thread, at the moment it happens.
        observers = [
            centre.addObserver(forName: NSWindow.didBecomeKeyNotification, object: nil, queue: nil) { [weak self] _ in
                MainActor.assumeIsolated { self?.keyboard.isHeld = true }
            },
            centre.addObserver(forName: NSWindow.didResignKeyNotification, object: nil, queue: nil) { [weak self] note in
                let gone = (note.object as? NSWindow).map(ObjectIdentifier.init)
                MainActor.assumeIsolated { self?.look(without: gone) }
            },
            centre.addObserver(forName: NSApplication.didResignActiveNotification, object: nil, queue: nil) { [weak self] _ in
                MainActor.assumeIsolated { self?.keyboard.isLeaving = false }
            },
        ]
    }

    /// Only the floating panels. Settings and the other windows belong to an app that the person brought to the front, so
    /// they keep it, and then Maximus does not type.
    private func giveUp() {
        for case let panel as OwnPanel in windows() { panel.giveUpKeyboard() }
        look(without: nil)
        keyboard.isLeaving = !keyboard.isHeld && front.isMaximus() && !hasOrdinaryWindow
        if keyboard.isLeaving, !front.handBack() { keyboard.isLeaving = false }
    }

    /// The settings or another window that belongs to an app in front.
    private var hasOrdinaryWindow: Bool { windows().contains { $0.isVisible && !$0.isMiniaturized && $0.styleMask.contains(.titled) } }

    private func look(without gone: ObjectIdentifier?) {
        keyboard.isHeld = windows().contains { $0.isKeyWindow && ObjectIdentifier($0) != gone }
    }
}
