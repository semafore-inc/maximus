/// Whether there is a server behind the bar, and how it stands with it.
public enum LinkState: Sendable, Equatable {
    /// There is none, as in the practice window.
    case none
    case connecting
    case connected
    /// It is lost, and is being made again by itself. Says why.
    case tryingAgain(String)
    /// The person has to change something first. Says what.
    case refused(String)
}

/// Why something that waits to be sent must not leave any more.
public enum Dropping: Sendable, Equatable, CaseIterable {
    /// The core turned the looking off. Pictures only.
    case requestOver
    /// The person hid an app, which the picture may show. Pictures only.
    case appHidden
    /// A password is being typed. Pictures and sound.
    case password
    /// The person stopped it. Pictures and sound.
    case stopped
}

extension LinkState {
    public var words: String {
        switch self {
        case .none: "No server"
        case .connecting: "Connecting"
        case .connected: "Connected"
        case .tryingAgain(let why): "\(why). Trying again"
        case .refused(let why): why
        }
    }

    /// What the bar says next to its state, so that practising is never taken for the real thing. While the connection is
    /// missing, the state itself says so.
    public func badge(isPractice: Bool, bar: BarState) -> (words: String, icon: String)? {
        if isPractice { return ("Practice", "graduationcap") }
        switch self {
        // There is nothing behind the bar at all until the restart.
        case _ where bar == .failed: return nil
        case .none: return ("No server", "wifi.slash")
        case .connected where bar != .offline: return ("Connected", "wifi")
        default: return nil
        }
    }
}
