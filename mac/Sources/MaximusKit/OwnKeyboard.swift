import Foundation

/// Whether one of Maximus's own windows has the keyboard. While it does, everything typed would go to Maximus, so it is
/// given up before something is typed into another app.
///
/// `isHeld` can be asked from any thread. The windows' code sets the rest.
public final class OwnKeyboard: @unchecked Sendable {
    private let lock = NSLock()
    private var held = false
    private var wish = KeepFocus.automatic

    /// Asks the windows to let go of it.
    @MainActor public var onGiveUp: () -> Void = {}

    public init() {}

    public var isHeld: Bool {
        get { lock.withLock { held } }
        set { lock.withLock { held = newValue } }
    }

    /// What the person chose about clicks in other apps. See `KeepFocus`.
    public var keeps: KeepFocus {
        get { lock.withLock { wish } }
        set { lock.withLock { wish = newValue } }
    }

    /// Whether a click should be done by the control's own app where that is possible, so that no app comes to the front and
    /// the keyboard stays where it is.
    public var keepsFocus: Bool {
        lock.withLock { wish == .always || (wish == .automatic && held) }
    }

    /// False if a window kept it all the same.
    @MainActor @discardableResult public func giveUp() -> Bool {
        if isHeld { onGiveUp() }
        return !isHeld
    }
}
