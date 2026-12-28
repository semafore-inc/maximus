import MaximusKit
import MaximusLink
import MaximusSignIn

/// Where requests go, as far as this copy can go there.
@MainActor struct ChosenServer {
    /// Nothing if no address belongs to it, or if this copy has no connection.
    let server: ServerPlace?
    /// In place of an address, where each connection wants a new grant.
    let entry: (any ServerEntry)?
    private let destination: Destination
    private let canConnect: Bool

    init(_ destination: Destination, canConnect: Bool, account: Account?, local: (any LocalServing)?) {
        (self.destination, self.canConnect) = (destination, canConnect)
        let entry: (any ServerEntry)? =
            switch destination {
            case .semafore: account?.entry
            case .thisMac: canConnect ? local?.entry : nil
            default: nil
            }
        self.entry = entry
        server = canConnect && entry == nil ? (try? destination.place()) ?? nil : nil
    }

    var isOne: Bool { entry != nil || server != nil }

    /// What counts now. There is no live view without a server, or while macOS does not allow it: it would ask the person about
    /// the screen again and again.
    func given(_ settings: AppSettings, canSee: Bool) -> AppSettings {
        guard !isOne || !canSee else { return settings }
        var given = settings
        given.liveScreen = false
        return given
    }

    /// What a new start needs, and why the token could not be read, if so.
    func wish(_ settings: AppSettings, canSee: Bool, _ tokens: any TokenStoring) -> (LiveWish, problem: String?) {
        let (access, problem) = access(tokens)
        return (LiveWish(settings: given(settings, canSee: canSee), server: access, hosted: entry), problem)
    }

    private func access(_ tokens: any TokenStoring) -> (ServerAccess?, String?) {
        guard canConnect, entry == nil else { return (nil, nil) }
        do {
            return (try destination.place().map { ServerAccess(place: $0, token: try tokens.token(for: $0)) }, nil)
        } catch {
            // Without its token it would only be turned away.
            return (nil, AppModel.words(for: error))
        }
    }
}
