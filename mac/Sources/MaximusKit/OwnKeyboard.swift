import Foundation

/// Whether one of Maximus's own windows has the keyboard. While it does, everything typed would go to Maximus, so it is
/// given up before something is typed into another app.
///
/// `isHeld` can be asked from any thread. The windows' code sets the rest.
public final class OwnKeyboard: @unchecked Sendable {
    private let lock = NSLock()
    private var held = false

    /// Asks the windows to let go of it.
    @MainActor public var onGiveUp: () -> Void = {}

    public init() {}

    public var isHeld: Bool {
        get { lock.withLock { held } }
        set { lock.withLock { held = newValue } }
    }

    /// False if a window kept it all the same.
    @MainActor @discardableResult public func giveUp() -> Bool {
        if isHeld { onGiveUp() }
        return !isHeld
    }
}
