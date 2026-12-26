import MaximusKit

/// What a request cannot do without. The bar says it at once, and sends nothing: a server that sees no screen only guesses.
public enum Missing: Sendable, Equatable {
    /// Nobody was chosen to do the thinking.
    case server
    /// This copy was made without the connection to one.
    case connection
    /// - Parameter wasAllowed: macOS allowed it before. Its entry then belongs to a copy with another signature, or was turned off.
    case permission(Permission, wasAllowed: Bool)

    /// The person paused the screen, perhaps before the app started again.
    case paused

    public var words: String {
        switch self {
        case .server: "Choose where Maximus runs first. Nothing was sent."
        case .connection: "This copy of Maximus was made without the connection to a server. Nothing was sent."
        case .paused: "Your screen is paused, so Maximus cannot see it. Nothing was sent."
        case .permission(.microphone, _): "Maximus cannot hear you, because macOS does not allow it the microphone."
        case .permission(let permission, wasAllowed: true):
            "\(Self.can(permission)), and nothing was sent. macOS allowed it before, most likely to an older copy of Maximus. "
                + permission.renewal
        case .permission(let permission, wasAllowed: false): "\(Self.can(permission)), and nothing was sent. Allow \(permission.systemName) first."
        }
    }

    /// The button that leads to what helps.
    public var button: String? {
        switch self {
        case .server: "Choose…"
        case .connection: nil
        case .permission: "Allow…"
        case .paused: "Continue and ask"
        }
    }

    private static func can(_ permission: Permission) -> String {
        permission == .screen ? "Maximus cannot see your screen" : "Maximus cannot click and type for you"
    }
}
