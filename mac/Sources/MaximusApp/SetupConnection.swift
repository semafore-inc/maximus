import Foundation
import MaximusKit
import MaximusLink
import MaximusSetup
import MaximusSignIn
import MaximusUI
import MaximusUpdate

/// Joins setup to the rest of the app. Setup itself knows nothing about the windows, the server or the updates.
@MainActor final class SetupConnection: SetupHost {
    private let model: AppModel
    private let updates: Updates
    private let showSettings: () -> Void

    init(model: AppModel, updates: Updates, showSettings: @escaping () -> Void) {
        self.model = model
        self.updates = updates
        self.showSettings = showSettings
    }

    var settings: AppSettings { model.settings }
    func change(_ change: (inout AppSettings) -> Void) { model.change(change) }
    var permissions: any PermissionAsking { model.permissions }
    func permissionsChanged() { model.lookAtPermissions() }
    var shortcutProblem: String? { model.problem }

    var canConnect: Bool { model.canConnect }
    var takesToken: Bool { model.canConnect }
    var account: Account? { model.account }
    var local: (any LocalServing)? { model.local }
    func use(_ draft: ModelDraft) -> String? { model.use(draft) }
    var connection: LinkState? {
        guard model.usesServer else { return nil }
        // Nothing is tried any more, whatever the Keychain gave.
        guard !model.session.hasFailed else {
            return .refused("Maximus must be restarted. Press Restart in its bar, or quit it and open it again.")
        }
        // Without its token, the model does not even try.
        guard model.session.linkState != .none else {
            return .refused("Your Keychain did not give Maximus the token of this server. Open Maximus again and allow it, or enter the token again.")
        }
        return model.session.linkState
    }
    var passedOn: PassedOn {
        guard model.usesServer else { return .notSaid }
        return switch model.session.onward {
        case .notSaid: .notSaid
        case .nowhere: .nowhere
        case .service(let name): .service(name)
        }
    }
    /// Never by changing the settings alone: the model checks the address, keeps the token and makes a new connection.
    func useServer(_ destination: Destination, token: String) -> String? {
        guard case .server(let address) = destination else {
            model.choose(destination)
            return nil
        }
        // The same one, only written another way. Connecting again would end a task that is running.
        if token.isEmpty, [.connecting, .connected].contains(connection), (try? ServerPlace(address)) == model.server {
            model.choose(model.settings.destination)
            return nil
        }
        return model.useServer(address: address, token: token) ? nil : model.serverProblem ?? "This server cannot be used."
    }

    var hearing: (any HearingFilesLoading)? { model.hearing }
    var heardHere: HeardHere { model.heardHere }

    func openSettings() { showSettings() }

    var looksForUpdates: Bool? {
        get { updates.looksDaily }
        set { updates.looksDaily = newValue }
    }
    func finished() { updates.start() }
}

extension AppModel {
    /// What an update has to wait for.
    var doing: Doing {
        // The microphone alone is no work. It is on all the time, and comes back by itself after the update.
        if session.isBusy { return .working }
        return switch session.bar {
        case .idle, .failed: .nothing
        case .offline: session.linkState == .resting ? .nothing : .offline
        case .listening, .working, .review, .paused: .working
        }
    }
}
