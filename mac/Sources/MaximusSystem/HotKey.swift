import Carbon.HIToolbox
import Foundation
import MaximusKit

/// One global shortcut. macOS hands over only this combination, so it needs no permission and sees no other key.
@MainActor public final class HotKey {
    private var reference: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private let pressed: @MainActor () -> Void

    public init(pressed: @escaping @MainActor () -> Void) { self.pressed = pressed }

    /// Gives false if another app already has the shortcut.
    @discardableResult public func use(_ shortcut: Shortcut) -> Bool {
        remove()
        if handler == nil {
            var kind = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
            let me = Unmanaged.passUnretained(self).toOpaque()
            InstallEventHandler(
                GetApplicationEventTarget(),
                { _, _, me in
                    guard let me else { return noErr }
                    let hotKey = Unmanaged<HotKey>.fromOpaque(me).takeUnretainedValue()
                    MainActor.assumeIsolated { hotKey.pressed() }
                    return noErr
                }, 1, &kind, me, &handler)
        }
        let id = EventHotKeyID(signature: 0x4D58_4D53, id: 1)
        return RegisterEventHotKey(
            shortcut.keyCode, shortcut.modifiers, id, GetApplicationEventTarget(), 0, &reference) == noErr
    }

    public func remove() {
        reference.map { _ = UnregisterEventHotKey($0) }
        reference = nil
    }
}
