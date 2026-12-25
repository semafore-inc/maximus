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
    /// How it stands with the server. Nothing while none is used, as in the practice window.
    var connection: LinkState? { get }
    /// Saves the choice. Gives the problem in plain words if it cannot be used.
    func useServer(_ destination: Destination, token: String) -> String?

    /// Nothing while the practice window is off, because Maximus uses the real computer.
    var practice: (any SetupPractice)? { get }
    func openPractice()
    func openSettings()

    /// Whether it looks for a new version each day. Nothing if this copy cannot update itself.
    var looksForUpdates: Bool? { get set }
    /// The person has finished setup.
    func finished()
}

/// The practice window, as far as setup needs it.
@MainActor public protocol SetupPractice: AnyObject {
    /// Starts a task that takes long enough to stop it.
    func play()
    /// Ends it, because the person went on to something else.
    func halt()
    var isPlaying: Bool { get }
    /// How often the person stopped the task that `play` starts, and how many tasks ran to their end.
    var stops: Int { get }
    var finishedTasks: Int { get }
}

/// How far an exercise is.
enum Exercise: Equatable { case ready, running, done, missed }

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
