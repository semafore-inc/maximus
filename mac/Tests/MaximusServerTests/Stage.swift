import Foundation
import MaximusKit
import MaximusLink

@testable import MaximusServer

/// A folder of its own for each test, with a stand-in for the server in it.
@MainActor final class Stage {
    struct Start: Decodable {
        let arguments: [String]
        let key: String
        let token: String
        let environment: [String: String]
        let pid: pid_t
    }

    nonisolated let folder = URL.temporaryDirectory.appending(path: "maximus-server-\(UUID().uuidString)")
    let keys = MemoryModelKeys()
    let places: ServerPlaces
    let files: ServerFiles
    private(set) var server: LocalServer!

    init(key: String? = "good", timing: LocalServer.Timing = Stage.quick, hasFiles: Bool = true) throws {
        places = ServerPlaces(spent: folder.appending(path: "Data/spent.json"), log: folder.appending(path: "Logs/server.log"))
        files = ServerFiles(folder: folder.appending(path: "Server"))
        try FileManager.default.createDirectory(at: files.python.deletingLastPathComponent(), withIntermediateDirectories: true)
        let script = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "made_up_server.py").path
        try Data("#!/bin/sh\nexec /usr/bin/python3 '\(script)' \"$@\"\n".utf8).write(to: files.python)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: files.python.path)
        if let key { keys.save(try ModelKey(key), for: "openrouter.ai") }
        let record = record.path
        server = LocalServer(files: hasFiles ? files : nil, places: places, keys: keys, timing: timing) { order in
            ServerOrder(command: order.command, environment: order.environment.merging(["MADE_UP_RECORD": record]) { $1 })
        }
    }

    nonisolated static let quick = LocalServer.Timing(start: .seconds(60), look: .milliseconds(20), lived: .seconds(5), pauses: [.milliseconds(50)])
    static let wish = LocalWish(model: .usual, usdPerDay: 5)
    private nonisolated var record: URL { folder.appending(path: "record") }

    var starts: [Start] {
        let text = (try? String(contentsOf: record, encoding: .utf8)) ?? ""
        return text.split(separator: "\n").compactMap { try? JSONDecoder().decode(Start.self, from: Data($0.utf8)) }
    }

    /// Waits for it, at most as long as a slow computer needs.
    func until(_ isSo: @MainActor () -> Bool) async -> Bool {
        let latest = ContinuousClock.now + .seconds(60)
        while !isSo() {
            guard ContinuousClock.now < latest else { return false }
            try? await Task.sleep(for: .milliseconds(10))
        }
        return true
    }

    func isAlive(_ pid: pid_t) -> Bool { kill(pid, 0) == 0 }

    func clear() async {
        server.run(nil)
        let pids = starts.map(\.pid)
        _ = await until { !pids.contains(where: self.isAlive) }
        try? FileManager.default.removeItem(at: folder)
    }
}
