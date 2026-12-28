import Foundation
import MaximusKit
import MaximusLink

/// How the server is started for a choice of the person. It reads all of this from its environment: see `server/SELF_HOSTING.md`.
struct ServerOrder: Equatable, Sendable {
    let command: [String]
    let environment: [String: String]

    init(command: [String], environment: [String: String]) { (self.command, self.environment) = (command, environment) }

    /// It asks for the token and the key at its input, because other programs of the person can read its environment.
    ///
    /// - Parameter inherited: the environment of the app, of which little is handed on.
    init(_ wish: LocalWish, files: ServerFiles, places: ServerPlaces, port: UInt16, inherited: [String: String]) {
        // -I: nothing from the person's own Python, and nothing from the folder it runs in. -B: it writes nothing into the app.
        command = [files.python.path, "-I", "-B", "-m", "maximus_server", "--host", "127.0.0.1", "--port", String(port), "--ask-for-token", "--ask-for-key"]
        var given = inherited.filter { ["HOME", "LANG", "PATH", "TMPDIR", "USER"].contains($0.key) }
        switch wish.model {
        case .hosted(let id):
            given["MAXIMUS_MODEL_SERVICE"] = "openrouter"
            given["MAXIMUS_MODEL_FILE"] = files.model(id).path
            given["MAXIMUS_MODEL_SPENT_FILE"] = places.spent.path
            // One limit for the person to think about. A session here can last for days.
            for limit in ["DAY", "SESSION"] { given["MAXIMUS_MODEL_USD_PER_\(limit)"] = String(wish.usdPerDay) }
        case .own(let own):
            given["MAXIMUS_MODEL_URL"] = own.address
            given["MAXIMUS_MODEL"] = own.name
            given["MAXIMUS_TELL_MODEL_HOST"] = "yes"
            if let kind = own.kind { given["MAXIMUS_MODEL_FILE"] = files.model(kind).path }
        }
        environment = given
    }
}
