import Foundation

/// The server inside the app: a Python of its own, the server's code and the files of the models. `scripts/build-server.sh` makes it.
struct ServerFiles: Sendable, Equatable {
    /// `Maximus.app/Contents/Resources/Server/arm64`, or `x86_64`.
    let folder: URL

    static let kind: String = {
        #if arch(arm64)
            "arm64"
        #else
            "x86_64"
        #endif
    }()

    var python: URL { folder.appending(path: "bin/python3") }
    func model(_ id: String) -> URL { folder.appending(path: "models/\(id).json") }

    /// Nothing if this copy has none, as with `swift run`.
    static func inside(_ resources: URL?) -> ServerFiles? {
        guard let resources else { return nil }
        let files = ServerFiles(folder: resources.appending(path: "Server/\(kind)"))
        return FileManager.default.isExecutableFile(atPath: files.python.path) ? files : nil
    }
}

/// What the server keeps on this Mac: what was spent, and its log, which has no word that anybody said or typed and no picture.
struct ServerPlaces: Sendable, Equatable {
    let spent: URL
    let log: URL

    static let usual = ServerPlaces(
        spent: URL.applicationSupportDirectory.appending(path: "Maximus/Server/spent.json"),
        log: URL.libraryDirectory.appending(path: "Logs/Maximus/server.log"))

    var formerLog: URL { log.deletingLastPathComponent().appending(path: "server-before.log") }

    /// Only this person can read them.
    func prepare() throws {
        let files = FileManager.default, mine: [FileAttributeKey: Any] = [.posixPermissions: 0o700]
        for folder in [spent, log].map({ $0.deletingLastPathComponent() }) {
            try files.createDirectory(at: folder, withIntermediateDirectories: true, attributes: mine)
        }
    }

    /// The log of the last run of the app stays, and no older one.
    func startLog() throws {
        try prepare()
        let files = FileManager.default
        if files.fileExists(atPath: log.path) {
            try? files.removeItem(at: formerLog)
            try files.moveItem(at: log, to: formerLog)
        }
        guard files.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600]) else { throw CocoaError(.fileWriteUnknown) }
    }

    var logSize: UInt64 { ((try? FileManager.default.attributesOfItem(atPath: log.path))?[.size] as? UInt64) ?? 0 }

    /// Why the server ended by itself, in its own words, which it writes last. Nothing if it did not say.
    func complaint(after start: UInt64) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: log) else { return nil }
        defer { try? handle.close() }
        guard (try? handle.seek(toOffset: start)) != nil, let data = try? handle.read(upToCount: 1 << 20) else { return nil }
        let mark = "maximus-server: "
        let line = String(decoding: data, as: UTF8.self).split(separator: "\n").last { $0.hasPrefix(mark) }
        return line.map { String($0.dropFirst(mark.count)) }
    }
}
