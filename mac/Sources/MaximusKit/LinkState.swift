/// Whether there is a server behind the bar, and how it stands with it.
public enum LinkState: Sendable, Equatable {
    /// There is none, as in the practice window.
    case none
    /// Maximus is not used, so there is no connection. The next use makes one.
    case resting
    case connecting
    case connected
    /// It is lost, and is being made again by itself. Says why.
    case tryingAgain(String)
    /// The server ended the connection as planned, and the next one is made at once. Not worth a word if it is there soon.
    case moving
    /// There is a server, and it needs a while. The connection comes by itself.
    case waiting(ServerWait)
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
    /// The screen was locked or fell asleep. Pictures and sound.
    case away
    /// The person stopped it. Pictures and sound.
    case stopped
}

extension LinkState {
    /// There is nothing to do or to wait for. The next request will reach the server.
    public var isReady: Bool { self == .connected || self == .resting }

    public var words: String {
        switch self {
        case .none: "No server"
        case .resting: "Connects when you ask for something"
        case .connecting: "Connecting"
        case .connected, .moving: "Connected"
        case .tryingAgain(let why): "\(why). Trying again"
        case .waiting(let wait): wait.words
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
        case .resting: return ("Connects when you ask", "wifi")
        case .moving: return ("Connected", "wifi")
        case .connected where bar != .offline: return ("Connected", "wifi")
        default: return nil
        }
    }
}
