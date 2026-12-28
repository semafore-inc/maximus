import Foundation

/// Whether one of Maximus's own windows has the keyboard. While it does, everything typed would go to Maximus, so it is
/// given up before something is typed into another app.
///
/// `isHeld` can be asked from any thread. The windows' code sets the rest.
public final class OwnKeyboard: @unchecked Sendable {
    private let lock = NSLock()
    private var held = false
    private var wish = KeepFocus.automatic
    private var draft = false
    private var leaving = false

    /// Asks the windows to let go of it.
    @MainActor public var onGiveUp: () -> Void = {}

    /// Whether Maximus is the app in front, also without a window that has the keyboard. Keys then still go to it.
    @MainActor public var isInFront: () -> Bool = { false }
    /// Whether the person still holds Return.
    @MainActor public var isReturnDown: () -> Bool = { false }

    public init() {}

    /// Another app was asked to come to the front, and Maximus is not told yet that it did.
    public var isLeaving: Bool {
        get { lock.withLock { leaving } }
        set { lock.withLock { leaving = newValue } }
    }

    public var isHeld: Bool {
        get { lock.withLock { held } }
        set { lock.withLock { held = newValue } }
    }

    /// What the person chose about clicks in other apps. See `KeepFocus`.
    public var keeps: KeepFocus {
        get { lock.withLock { wish } }
        set { lock.withLock { wish = newValue } }
    }

    /// Whether the person has words in the bar's field that were not sent yet.
    public var hasDraft: Bool {
        get { lock.withLock { draft } }
        set { lock.withLock { draft = newValue } }
    }

    /// Whether a click should be done by the control's own app where that is possible, so that no app comes to the front and
    /// the keyboard stays where it is. Left alone, that is only while the person writes: with the settings window in front
    /// or an empty bar, the other app has to get the keyboard, or nothing could be typed into it afterwards.
    public var keepsFocus: Bool {
        lock.withLock { wish == .always || (wish == .automatic && held && draft) }
    }

    /// False if a window kept it all the same.
    @MainActor @discardableResult public func giveUp() -> Bool {
        if isHeld || isInFront() { onGiveUp() }
        return !isHeld
    }
}
