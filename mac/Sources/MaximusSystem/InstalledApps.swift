import Foundation
import MaximusKit

/// Finds an app by its name, in the usual folders only. A name is never treated as a path.
enum InstalledApps {
    static let folders = [FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications").path, "/Applications", "/System/Applications", "/System/Applications/Utilities", "/Applications/Utilities"]

    /// Read-only parts of macOS. Not all of /System: the person's own files can be reached under it too.
    private static let system = ["/System/Applications/", "/System/Cryptexes/", "/System/Volumes/Preboot/Cryptexes/"]

    struct Found: Equatable {
        let url: URL
        let name: String
        let bundle: String
    }

    static func find(_ name: String, in folders: [String] = folders) -> Found? {
        let supplied = name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let aliases = ["chrome": "google chrome", "vscode": "visual studio code", "vs code": "visual studio code"]
        let wanted = supplied.hasSuffix(".app") ? String(supplied.dropLast(4)) : supplied
        guard !wanted.isEmpty, !wanted.contains("/"), !wanted.hasPrefix(".") else { return nil }
        for folder in folders {
            let apps = (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []
            if let match = apps.first(where: { $0.lowercased() == wanted + ".app" }) {
                // A second app with the same name further on is not tried: the first one is what would open.
                return app(at: URL(fileURLWithPath: folder).appendingPathComponent(match), folders)
            }
        }
        if let canonical = aliases[wanted] { return find(canonical, in: folders) }
        return nil
    }

    /// Only a real app. A script or a workflow that was saved as an app can do anything, so it is left to the person.
    private static func app(at link: URL, _ folders: [String]) -> Found? {
        let url = link.resolvingSymlinksInPath()
        let home = url.deletingLastPathComponent().path
        // Safari's entry is a link into /System.
        let allowed = folders.map { URL(fileURLWithPath: $0).resolvingSymlinksInPath().path }
        guard url.pathExtension.lowercased() == "app", allowed.contains(home) || Self.system.contains(where: home.hasPrefix),
            // Read from the disk each time. `Bundle` remembers what was at a path, even after another app replaced it.
            let info = CFBundleCopyInfoDictionaryInDirectory(url as CFURL) as? [String: Any],
            let id = info["CFBundleIdentifier"] as? String, info["CFBundlePackageType"] as? String == "APPL",
            let program = info["CFBundleExecutable"] as? String,
            isCompiled(url.appendingPathComponent("Contents/MacOS/\(program)")),
            !holdsScript(url)
        else { return nil }
        // The entry in the Applications folder, which is what Finder would open.
        return Found(url: link, name: link.deletingPathExtension().lastPathComponent, bundle: id)
    }

    /// A shell script can be the program of an app too, so the file has to begin like a compiled one.
    private static func isCompiled(_ program: URL) -> Bool {
        guard FileManager.default.isExecutableFile(atPath: program.path), let file = try? FileHandle(forReadingFrom: program),
            let start = try? file.read(upToCount: 4)
        else { return false }
        return compiled.contains(Array(start))
    }

    /// The first bytes of a program for one kind of processor, and of one for several.
    static let compiled: Set<[UInt8]> = [[0xCF, 0xFA, 0xED, 0xFE], [0xCA, 0xFE, 0xBA, 0xBE], [0xCA, 0xFE, 0xBA, 0xBF]]

    private static func holdsScript(_ url: URL) -> Bool {
        // AppleScript, Automator, and Platypus, whose program is compiled and runs the script beside it.
        [
            "Contents/Resources/Scripts/main.scpt", "Contents/Resources/Scripts/main.scptd", "Contents/document.wflow",
            "Contents/Resources/script",
        ].contains { FileManager.default.fileExists(atPath: url.appendingPathComponent($0).path) }
    }

    /// What the core is told about it. Nothing is opened.
    static func reading(_ name: String, in folders: [String] = folders, own: String? = Bundle.main.bundleIdentifier) -> ControlReading {
        guard let app = find(name, in: folders) else { return .nothing }
        return ControlReading(at: Place(found: true, app: app.name, bundle: app.bundle, own: app.bundle == own), appURL: app.url,
            identity: ControlIdentity(process: 0, element: app.url))
    }

    /// The app to open: the one that was found, if the core judged that bundle and it is still what is there. The name is
    /// not looked up again.
    static func checked(_ bundle: String?, expecting: ControlReading?, in folders: [String] = folders) -> URL? {
        guard let bundle, let at = expecting?.at, at.found, !at.own, at.bundle == bundle, let url = expecting?.appURL,
            let now = app(at: url, folders), now.bundle == bundle
        else { return nil }
        return url
    }
}
