import MaximusKit

/// What a request cannot do without. The bar says it at once, and sends nothing: a server that sees no screen only guesses.
public enum Missing: Sendable, Equatable {
    /// Nobody was chosen to do the thinking.
    case server
    /// This copy was made without the connection to one.
    case connection
    /// The server in this app has no key for the model.
    case key
    /// - Parameter wasAllowed: macOS allowed it before. Its entry then belongs to a copy with another signature, or was turned off.
    case permission(Permission, wasAllowed: Bool)

    /// The person paused the screen, perhaps before the app started again.
    case paused

    /// - Parameter app: the name that macOS shows in its lists.
    public func words(for app: String) -> String {
        switch self {
        case .server: "Choose where Maximus runs first. Nothing was sent."
        case .connection: "This copy of Maximus was made without the connection to a server. Nothing was sent."
        case .key: "Maximus needs your OpenRouter key first. Nothing was sent."
        case .paused: "Your screen is paused, so Maximus cannot see it. Nothing was sent."
        case .permission(.microphone, _): "Maximus cannot hear you, because macOS does not allow it the microphone."
        case .permission(.accessibility, let wasAllowed):
            "Maximus cannot click and type for you. It can still explain and point. "
                + (wasAllowed ? "macOS allowed it before and refuses it now. " + Permission.accessibility.renewal(for: app) : "To change that, allow Accessibility.")
        case .permission(let permission, wasAllowed: true):
            "Maximus cannot see your screen, and nothing was sent. macOS allowed it before and refuses it now. " + permission.renewal(for: app)
        case .permission(let permission, wasAllowed: false): "Maximus cannot see your screen, and nothing was sent. Allow \(permission.systemName) first."
        }
    }

    /// The button that leads to what helps.
    public var button: String? {
        switch self {
        case .server: "Choose…"
        case .connection: nil
        case .key: "Enter it…"
        case .permission: "Allow…"
        case .paused: "Continue and ask"
        }
    }
}
