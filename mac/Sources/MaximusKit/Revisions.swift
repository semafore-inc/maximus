import Foundation

/// What this copy of the app is made of. The app fills it in once, at its start.
public struct BuildRevisions: Sendable, Equatable {
    /// The Swift client that talks to a server. A copy can be built without it, and then connects to nothing.
    public enum Client: Sendable, Equatable {
        case none
        /// `revision` is the commit of the client's source, if the build wrote it down.
        case built(protocolVersion: String?, revision: String?)
    }

    /// As in the app's description. A build from the source that is not a packaged app has none, or "0".
    public var version: String?
    /// The commit that the app was built from. A build with changes that are in no commit names none.
    public var commit: String?
    /// As the core itself says it: its version, and its commit in brackets.
    public var core: String?
    public var client: Client

    public init(version: String?, commit: String?, core: String?, client: Client) {
        (self.version, self.commit, self.core, self.client) = (version, commit, core, client)
    }

    /// From the description of the app, `Info.plist`. The build writes `MaximusCommit` and `MaximusClient` there.
    public init(info: [String: Any], core: String?, client: Client) {
        self.init(version: info["CFBundleShortVersionString"] as? String, commit: info["MaximusCommit"] as? String, core: core, client: client)
    }

    /// The commit of the client's source, as the build wrote it into the description of the app.
    public static func clientRevision(in info: [String: Any]) -> String? { (info["MaximusClient"] as? String).flatMap(Said.text) }
}

/// What a server may have said is shown as short text, and as nothing else.
private enum Said {
    static func text(_ value: String) -> String? {
        let clean = String(String.UnicodeScalarView(value.unicodeScalars.filter { !CharacterSet.controlCharacters.contains($0) }).prefix(120))
            .trimmingCharacters(in: .whitespaces)
        return clean.isEmpty ? nil : clean
    }
    static func text(_ value: JSONValue?) -> String? { value?.string.flatMap(text) }
    static func count(_ value: JSONValue?) -> Int? { value?.int.flatMap { (0..<(1 << 40)).contains($0) ? $0 : nil } }
}

/// What the server said about itself in `maximus.ready`: `revisions` and `runtime`. See contract/README.md.
public struct ServerRevisions: Sendable, Equatable {
    public struct Served: Sendable, Equatable {
        public var name: String, provider: String
        public init(name: String, provider: String) { (self.name, self.provider) = (name, provider) }
        init?(_ value: JSONValue?) {
            guard let fields = value?.object else { return nil }
            self.init(name: Said.text(fields["name"]) ?? "unnamed", provider: Said.text(fields["provider"]) ?? About.notSaid)
        }
        var words: String { "\(name) at \(provider)" }
    }

    /// The screen runtime of the server, and what it lets through from one device.
    public struct Runtime: Sendable, Equatable {
        /// What a server with the newer runtime takes. `PICTURES_PER_SECOND` in the server's `newer.py`.
        public static let fullRate = 4
        public var semafore: String, rate: Int?, bytes: Int?, areas: Bool
        init?(_ value: JSONValue?) {
            guard let fields = value?.object, let semafore = Said.text(fields["semafore"]) else { return nil }
            (self.semafore, rate, bytes, areas) = (semafore, Said.count(fields["rate"]), Said.count(fields["bytes"]), fields["areas"]?.bool == true)
        }
        public var isOlder: Bool { !areas || (rate ?? Self.fullRate) < Self.fullRate }
        var pictures: String? { rate.map { "\($0) picture\($0 == 1 ? "" : "s") a second" } }
        var kind: String { areas ? "only what changed" : "always whole" }
        var words: String {
            (["semafore \(semafore)", pictures, bytes.map { "of at most \($0 / 1024) KiB" }, kind] as [String?]).compactMap { $0 }.joined(separator: ", ")
        }
    }

    /// Whether the server said `revisions` at all. An older one does not.
    public var said: Bool
    public var server: String?, revision: String?
    public var model: Served?
    /// `noCheck` and `noSpeech` are true if the server said that it has none.
    public var check: Served?, noCheck: Bool
    public var speech: String?, noSpeech: Bool
    public var runtime: Runtime?

    public init(revisions: JSONValue?, runtime: JSONValue?) {
        let fields = revisions?.object
        said = fields != nil
        (server, revision) = (Said.text(fields?["server"]), Said.text(fields?["revision"]))
        model = Served(fields?["model"])
        (check, noCheck) = (Served(fields?["check"]), fields?["check"] == .bool(false))
        (speech, noSpeech) = (Said.text(fields?["speech"]), fields?["speech"] == .bool(false))
        self.runtime = Runtime(runtime)
    }
}

/// The About section of the settings: every revision that is in play, and in plain words what matters about them.
public struct About: Sendable, Equatable {
    public struct Row: Sendable, Equatable, Identifiable {
        public var name: String, value: String
        public var id: String { name }
        public var line: String { "\(name): \(value)" }
    }

    static let notSaid = "not said"
    static let unknown = "revision unknown"

    /// This copy of the app.
    public let app: [Row]
    /// What the server said. Empty without a connection, and for a server that says nothing.
    public let server: [Row]
    /// A mismatch that matters, in plain words.
    public let notes: [String]

    /// `server` is nil while there is no connection that is ready.
    public init(build: BuildRevisions, server said: ServerRevisions?) {
        let version = build.version.flatMap { $0 == "0" || $0.isEmpty ? nil : $0 } ?? "not a released version"
        let client: String
        var notes: [String] = []
        switch build.client {
        case .none:
            client = "built without it"
            notes.append("This copy of Maximus was built without the client library, so it cannot connect to a server.")
        case .built(let protocolVersion, let revision):
            client = [protocolVersion.map { "protocol \($0)" }, revision.map { "revision \($0)" } ?? Self.unknown].compactMap { $0 }.joined(separator: ", ")
        }
        app = [
            Row(name: "Maximus", value: "\(version) (\(build.commit.map { String($0.prefix(12)) } ?? Self.unknown))"),
            Row(name: "Core", value: build.core ?? Self.unknown), Row(name: "Client library", value: client),
        ]
        guard build.client != .none else {
            (server, self.notes) = ([], notes)
            return
        }
        guard let said else {
            (server, self.notes) = ([], notes + ["Not connected to a server, so nothing is known about it."])
            return
        }
        var rows: [Row] = []
        if said.said {
            rows.append(Row(name: "Server", value: "\(said.server ?? Self.notSaid) (\(said.revision ?? Self.unknown))"))
        } else {
            notes.append("This server does not say which revisions it runs, so it is older than this app.")
        }
        if let runtime = said.runtime {
            rows.append(Row(name: "Live connection", value: runtime.words))
            if runtime.isOlder {
                notes.append(
                    "This server uses semafore \(runtime.semafore), which takes \(runtime.pictures ?? "fewer pictures"), \(runtime.kind). A newer one takes \(ServerRevisions.Runtime.fullRate) a second, and only what changed."
                )
            }
        } else {
            notes.append("This server does not say which version of semafore it uses, so it is an older one.")
        }
        if said.said {
            rows += [
                Row(name: "Action model", value: said.model?.words ?? Self.notSaid),
                Row(name: "Checking model", value: said.noCheck ? "none" : said.check?.words ?? Self.notSaid),
                Row(name: "Speech recogniser", value: said.noSpeech ? "none" : said.speech ?? Self.notSaid),
            ]
        }
        (server, self.notes) = (rows, notes)
    }

    /// All of it as text, to copy into a report.
    public var summary: String { ((app + server).map(\.line) + notes.map { "Note: \($0)" }).joined(separator: "\n") }
}
