import MaximusKit

/// A server, and the word that opens it.
public struct ServerAccess: Sendable, Equatable {
    public let place: ServerPlace
    public let token: ServerToken?
    public init(place: ServerPlace, token: ServerToken?) { (self.place, self.token) = (place, token) }
}

extension Destination {
    /// The server that this stands for. The two at Semafore have a ``ServerEntry`` instead.
    public func place() throws(ServerPlace.Problem) -> ServerPlace? {
        switch self {
        case .notChosen, .semafore, .ownApp: nil
        case .thisMac: .thisMac
        case .server(let address): try ServerPlace(address)
        }
    }
}
