import Foundation
import MaximusKit
import MaximusSignIn

/// What setup needs from the app. Everything that reaches the Mac comes through here, so tests can hand in fakes.
@MainActor public protocol SetupHost: AnyObject {
    var settings: AppSettings { get }
    func change(_ change: (inout AppSettings) -> Void)
    var permissions: any PermissionAsking { get }
    /// Why the chosen shortcut does not work, if it does not.
    var shortcutProblem: String? { get }

    /// Whether this copy can connect to a server at all.
    var canConnect: Bool { get }
    /// Whether it takes a token for the person's own server.
    var takesToken: Bool { get }
    /// The sign-in at the hosted Maximus. Nothing if this copy has none to offer.
    var account: Account? { get }
    /// How it stands with the server. Nothing while none is used.
    var connection: LinkState? { get }
    /// Saves the choice. Gives the problem in plain words if it cannot be used.
    func useServer(_ destination: Destination, token: String) -> String?

    /// What speech needs on this Mac. Nothing if this copy cannot load it.
    var hearing: (any HearingFilesLoading)? { get }

    /// What this Mac turns into text itself.
    var heardHere: HeardHere { get }

    /// macOS allowed something, or took it back.
    func permissionsChanged()
    func openSettings()

    /// Whether it looks for a new version each day. Nothing if this copy cannot update itself.
    var looksForUpdates: Bool? { get set }
    /// The person has finished setup.
    func finished()
}

/// Whether the app was moved out of the disk image. From inside it, macOS forgets permissions and no update can be installed.
public enum InstallPlace: Sendable, Equatable {
    case installed, download

    init(path: String, isReadOnly: Bool) {
        self = isReadOnly || path.contains("/AppTranslocation/") ? .download : .installed
    }

    public static var now: InstallPlace {
        let url = Bundle.main.bundleURL
        let isReadOnly = (try? url.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly ?? false
        return InstallPlace(path: url.path, isReadOnly: isReadOnly)
    }
}
