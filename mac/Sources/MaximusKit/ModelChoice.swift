import Foundation

/// A model that Maximus knows how to ask. Its file is in `server/deploy/models/`, and a test compares the two.
public struct KnownModel: Sendable, Hashable, Identifiable {
    /// The name of its file, without `.json`.
    public let id: String
    public let title: String
    /// What a person needs to know to choose.
    public let text: String
    /// Whether it can be used at OpenRouter. The others are for a server of the person's own.
    public let isHosted: Bool
    /// Whether somebody has used it for real tasks with this app. None was measured.
    public let isTried: Bool

    /// For a list, where nobody sees `text`.
    public var name: String { isTried ? title : "\(title) (not tried yet)" }

    public static let all = [
        KnownModel(
            id: "deepseek-v4.1-flash-1214", title: "DeepSeek V4.1 Flash", text: "The usual choice. Maximus is tried out with this one.", isHosted: true, isTried: true),
        KnownModel(
            id: "inkling-2-small", title: "Inkling 2 Small", text: "Maximus was tried out with this one before.", isHosted: true, isTried: true),
        KnownModel(id: "qwen4-35b-fp8", title: "Qwen4 35B", text: "Not tried with real tasks yet.", isHosted: true, isTried: false),
        KnownModel(
            id: "muse-glimmer-1.5-30b", title: "Muse Glimmer 1.5", text: "Not tried with real tasks yet.", isHosted: true, isTried: false),
        KnownModel(id: "holo4-35b-fp8", title: "Holo4 35B", text: "Not tried with real tasks yet.", isHosted: false, isTried: false),
    ]
    public static let hosted = all.filter(\.isHosted)
    public static let usual = all[0]

    public static func named(_ id: String) -> KnownModel? { all.first { $0.id == id } }
}

/// A model on a server of the person's own that speaks the interface of OpenAI.
public struct OwnModel: Codable, Sendable, Hashable {
    /// Such as `http://127.0.0.1:8000/v1`.
    public var address: String
    /// As the server knows it.
    public var name: String
    /// How it wants to be asked, by the name of a ``KnownModel``. Nothing: like the Qwen models, which is the server's own rule.
    public var kind: String?

    public init(address: String = "", name: String = "", kind: String? = nil) { (self.address, self.name, self.kind) = (address, name, kind) }
}

/// Which model does the thinking for the server in this app.
public enum ModelChoice: Codable, Sendable, Hashable {
    /// At OpenRouter, by the name of a ``KnownModel``.
    case hosted(String)
    case own(OwnModel)

    public static let usual = ModelChoice.hosted(KnownModel.usual.id)

    /// One that an older or newer version has saved may not exist here.
    public var usable: ModelChoice {
        if case .hosted(let id) = self, KnownModel.hosted.contains(where: { $0.id == id }) != true { return .usual }
        return self
    }

    public var isHosted: Bool { if case .hosted = self { true } else { false } }
}

/// The most that may be spent at the model service in a day.
public enum DailyLimit {
    public static let usual = 5.0
    public static let choices = [1.0, 2, 5, 10, 20, 50]
    /// What the server takes.
    static let most = 1000.0
    public static func usable(_ usd: Double) -> Double { usd > 0 && usd <= most ? usd : usual }
}

extension OwnModel {
    public enum Problem: Error, Sendable, Equatable {
        case noAddress, noName, unreadable, hosted

        public var words: String {
            switch self {
            case .noAddress: "Enter the address of your model server. It looks like http://127.0.0.1:8000/v1."
            case .noName: "Enter the name of the model, as your model server knows it."
            case .unreadable: "This is not an address. It looks like http://127.0.0.1:8000/v1, without a name, a password or a key in it."
            case .hosted: "That is the address of OpenRouter. Choose a model at OpenRouter instead, so that its rules for privacy and your limit count."
            }
        }
    }

    /// The same without what was typed by accident.
    public func checked() throws(Problem) -> OwnModel {
        var (address, name) = (address.trimmingCharacters(in: .whitespacesAndNewlines), name.trimmingCharacters(in: .whitespacesAndNewlines))
        guard !address.isEmpty else { throw .noAddress }
        guard !name.isEmpty else { throw .noName }
        guard let parts = URLComponents(string: address), ["http", "https"].contains(parts.scheme?.lowercased()), let host = parts.host, !host.isEmpty,
            parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil, !address.contains(where: \.isWhitespace),
            !name.contains(where: \.isNewline)
        else { throw .unreadable }
        guard host.lowercased() != "openrouter.ai", !host.lowercased().hasSuffix(".openrouter.ai") else { throw .hosted }
        while address.hasSuffix("/") { address.removeLast() }
        return OwnModel(address: address, name: name, kind: kind.flatMap(KnownModel.named)?.id)
    }

    /// Who gets the pictures.
    public var host: String { URLComponents(string: address)?.host?.lowercased() ?? address }

    /// Whose key it is: `https://box.local:443`. Another port can be another program, and without encryption others could read the key.
    public var origin: String {
        guard let parts = URLComponents(string: address), let scheme = parts.scheme?.lowercased() else { return address }
        return "\(scheme)://\(host):\(parts.port ?? (scheme == "https" ? 443 : 80))"
    }

    public var isOnThisMac: Bool { ["localhost", "127.0.0.1", "[::1]", "::1"].contains(host) }

    /// Pictures and the key could be read on the way.
    public var isOpenToOthers: Bool {
        guard let parts = URLComponents(string: address), parts.scheme?.lowercased() == "http", parts.host?.isEmpty == false else { return false }
        return !isOnThisMac
    }
}
