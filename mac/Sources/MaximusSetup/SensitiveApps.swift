import AppKit

public struct FoundApp: Sendable, Equatable, Identifiable {
    public let id: String
    public let name: String
    public init(id: String, name: String) { (self.id, self.name) = (id, name) }
}

/// Looks up apps by name only. Never opens or reads one.
@MainActor public protocol AppFinding {
    func installed(_ id: String) -> FoundApp?
    /// The apps that are open now, for adding one by hand.
    func open() -> [FoundApp]
}

public struct InstalledAppFinder: AppFinding {
    public init() {}

    public func installed(_ id: String) -> FoundApp? {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) else { return nil }
        let name = FileManager.default.displayName(atPath: url.path)
        return FoundApp(id: id, name: name.hasSuffix(".app") ? String(name.dropLast(4)) : name)
    }

    public func open() -> [FoundApp] {
        NSWorkspace.shared.runningApplications.compactMap { app in
            guard app.activationPolicy == .regular, let id = app.bundleIdentifier, id != Bundle.main.bundleIdentifier,
                let name = app.localizedName
            else { return nil }
            return FoundApp(id: id, name: name)
        }
        .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }
}

/// Apps that most people would not want anybody to look into.
enum SensitiveApps {
    enum Kind { case passwords, personal }
    struct Entry { let id: String, kind: Kind }

    /// The identifiers of apps from others are the ones that Homebrew's public list of apps gives for them.
    static let all =
        [
            "com.apple.Passwords", "com.apple.keychainaccess", "com.1password.1password", "com.bitwarden.desktop",
            "org.keepassxc.keepassxc", "com.lastpass.LastPass", "com.lastpass.lastpassmacdesktop", "me.proton.pass.electron",
            "in.sinew.Enpass-Desktop", "com.nordsec.nordpass", "com.hicknhacksoftware.MacPass",
            "com.keepersecurity.passwordmanager", "com.sibersystems.RoboFormMac", "com.ledger.live",
        ].map { Entry(id: $0, kind: .passwords) } + ["com.apple.MobileSMS", "com.apple.Photos"].map { Entry(id: $0, kind: .personal) }
}

/// One line on the page about hidden apps.
struct AppChoice: Equatable, Identifiable {
    let id: String
    let name: String
    var isHidden: Bool
}
