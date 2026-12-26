import Foundation
import MaximusLink

/// A key of the platform that opens sessions of one app, and nothing else. Somebody who runs Maximus there for themselves
/// alone needs no sign-in service. It never shows itself.
public struct AppKey: Sendable, Equatable {
    /// Everything about it but the key.
    public struct About: Codable, Sendable, Equatable {
        /// Where the platform is. Sessions are opened at the same place.
        public let address: String
        public let organisation: String
        public let app: String
        /// What the platform calls it. Whoever wants to take it back needs this.
        public let id: String
        public let ends: Date

        /// Where the sessions of this app are opened.
        var place: ServerPlace? { try? ServerPlace("\(address)/v1/apps/\(app)/sessions") }
        var grants: URL? { HostedService(address)?.url("/v1/orgs/\(organisation)/apps/\(app)/session-grants") }
    }

    public enum Unusable: Error, Sendable, Equatable, CaseIterable {
        case address, organisation, unreadable, canDoMore, noApp, renews, tooLong, over

        /// A key that Maximus does not want still works for whoever finds it on the clipboard.
        public var words: String {
            let still = "The key on the clipboard still works, so revoke it if you do not need it."
            return switch self {
            case .address: "This is not the address of a platform. It looks like api.example.com, and it needs encryption."
            case .organisation: "This is not the ID of an organisation. “sema-app org list” shows it."
            case .unreadable: "The clipboard has no key in it. Run the command, and then press Paste."
            case .canDoMore: "This key can do more than open sessions. Make one with the command that is shown here. \(still)"
            case .noApp: "This key is for all apps. Make one for a single app, with the command that is shown here. \(still)"
            case .renews: "This key can renew itself, so a stolen copy would never end. Make one with the command that is shown here. \(still)"
            case .tooLong: "This key lasts longer than 30 days. Make one with the command that is shown here. \(still)"
            case .over: "This key has run out already. Make a new one."
            }
        }
    }

    public let about: About
    let token: ServerToken

    init(about: About, token: ServerToken) { (self.about, self.token) = (about, token) }

    /// - Parameter pasted: what `sema-app org-key create --output json` prints.
    init(pasted: String, address: String, organisation: String, now: Date) throws(Unusable) {
        let address = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let service = HostedService(address.contains("://") ? address : "https://" + address),
            service.address.hasPrefix("https://"), (try? ServerPlace(service.address)) != nil
        else { throw .address }
        guard let organisation = Self.organisation(organisation) else { throw .organisation }
        guard let printed = try? JSONDecoder().decode(Printed.self, from: Data(pasted.utf8)), printed.ok,
            printed.data.token.hasPrefix("svc_"), let token = try? ServerToken(printed.data.token),
            let ends = Self.date(printed.data.expires_at),
            // Settings shows it as a part of a command.
            Self.organisation(printed.data.id) == printed.data.id
        else { throw .unreadable }
        let key = printed.data
        guard key.scopes == ["sessions:mint"], key.legacy_read_access != true else { throw .canDoMore }
        guard let app = key.app, Self.isName(app) else { throw .noApp }
        // The platform leaves this out for a key that does not renew itself.
        guard key.renewable != true else { throw .renews }
        guard ends > now else { throw .over }
        guard ends < now.addingTimeInterval(Self.longest) else { throw .tooLong }
        self.init(about: About(address: service.address, organisation: organisation, app: app, id: key.id, ends: ends), token: token)
    }

    /// The platform allows 30 days. One more, because the clock of this Mac can be wrong.
    private static let longest = 31 * 86400.0

    /// Nothing for what is no ID. It becomes a part of an address.
    static func organisation(_ typed: String) -> String? {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        return (1...128).contains(text.utf8.count) && text.utf8.allSatisfy(ServiceClient.isNameByte) && !isOption(text) ? text : nil
    }

    /// A command would take it for something else than a name.
    private static func isOption(_ text: String) -> Bool { text.hasPrefix("-") }

    static func isName(_ text: String) -> Bool {
        (1...63).contains(text.utf8.count) && !isOption(text)
            && text.utf8.allSatisfy { (0x30...0x39).contains($0) || (0x61...0x7A).contains($0) || $0 == 0x2D }
    }

    /// The platform writes parts of a second with as many digits as it likes, and macOS reads only three.
    private static func date(_ text: String) -> Date? {
        ISO8601DateFormatter().date(from: text.replacing(/\.[0-9]+/, with: ""))
    }

    private struct Printed: Decodable {
        struct Key: Decodable {
            let id: String, app: String?, scopes: [String], expires_at: String, token: String
            let renewable: Bool?, legacy_read_access: Bool?
        }
        let ok: Bool, data: Key
    }
}

extension AppKey.About {
    /// To end the key at the platform. Another program could have changed what is not locked up, and this is a command.
    var revoking: String? {
        guard AppKey.organisation(organisation) == organisation, AppKey.organisation(id) == id else { return nil }
        return "sema-app org-key revoke --org \(organisation) --key \(id)"
    }

    /// Where it belongs, to compare with what the platform says.
    var whereWords: String { "It belongs to the organisation \(organisation) at \(address)." }
    /// It is not on this Mac any more.
    var formerWords: String {
        "The last key for the app “\(app)” is not on this Mac any more, but it still works until \(day). "
            + (revoking == nil ? "You can end it at Semafore." : "To end it now, run this in Terminal:")
    }
    var day: String { ends.formatted(date: .long, time: .omitted) }

    /// From so many days before the end, the person hears of it.
    static let inTime = 7.0
    private static let day = 86400.0

    /// What to say about the end of the key, if it is near or past.
    public func warning(at now: Date) -> String? {
        let days = ends.timeIntervalSince(now) / Self.day
        guard days <= Self.inTime else { return nil }
        let new = "Make a new one in Settings, at “Maximus runs on”."
        guard days > 0 else { return "The key for your app at Semafore has run out. \(new)" }
        let left = days < 1 ? "less than a day" : days < 2 ? "1 day" : "\(Int(days)) days"
        return "The key for your app at Semafore runs out in \(left). \(new)"
    }
}
