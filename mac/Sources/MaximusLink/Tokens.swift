import Foundation
import Security

/// The word that opens the person's server. It never shows itself, so it cannot end up in a log by accident.
public struct ServerToken: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public struct Unusable: Error, Sendable, Equatable {
        public let words = "A token is one word of letters, digits and signs such as - . _ and ~. Please copy it again."
        public init() {}
    }

    private let text: String

    public init(_ typed: String) throws(Unusable) {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        // What a header can carry as one word. Nothing in it can end the header.
        guard !text.isEmpty, text.utf8.allSatisfy(Self.isPlain) else { throw Unusable() }
        self.text = text
    }

    /// Only for the connection and the Keychain.
    public func reveal() -> String { text }

    public var description: String { "a token, not shown" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: []) }

    private static func isPlain(_ byte: UInt8) -> Bool {
        switch byte {
        case UInt8(ascii: "a")...UInt8(ascii: "z"), UInt8(ascii: "A")...UInt8(ascii: "Z"),
            UInt8(ascii: "0")...UInt8(ascii: "9"):
            true
        default: "!#$%&'*+-.^_`|~".utf8.contains(byte)
        }
    }
}

/// Keeps one token for each server.
public protocol TokenStoring: Sendable {
    func token(for place: ServerPlace) throws -> ServerToken?
    /// Nothing for `token` removes the saved one.
    func save(_ token: ServerToken?, for place: ServerPlace) throws
}

/// In memory only. For tests and demo runs, which must not touch the person's Keychain.
public final class MemoryTokens: TokenStoring, @unchecked Sendable {
    private let lock = NSLock()
    private var tokens: [String: ServerToken] = [:]
    public init() {}
    public func token(for place: ServerPlace) -> ServerToken? { lock.withLock { tokens[place.host] } }
    public func save(_ token: ServerToken?, for place: ServerPlace) { lock.withLock { tokens[place.host] = token } }
}

/// The person's login Keychain. The entry is not copied to their other devices.
public struct KeychainTokens: TokenStoring {
    public struct Refused: Error, Sendable, Equatable {
        public let status: OSStatus
        public var words: String {
            "The Keychain said no: \(SecCopyErrorMessageString(status, nil) as String? ?? "error \(status)")"
        }
    }

    public init() {}

    static func entry(for place: ServerPlace) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "inc.semafore.maximus.server",
            kSecAttrAccount as String: place.host, kSecAttrSynchronizable as String: false,
        ]
    }

    public func token(for place: ServerPlace) throws -> ServerToken? {
        var query = Self.entry(for: place)
        query[kSecReturnData as String] = true
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = found as? Data else { throw Refused(status: status) }
        return try ServerToken(String(decoding: data, as: UTF8.self))
    }

    public func save(_ token: ServerToken?, for place: ServerPlace) throws {
        let entry = Self.entry(for: place)
        guard let token else {
            let status = SecItemDelete(entry as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw Refused(status: status) }
            return
        }
        let value = [kSecValueData as String: Data(token.reveal().utf8)]
        var status = SecItemUpdate(entry as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound {
            let new = entry.merging(value) { $1 }.merging([kSecAttrLabel as String: "Maximus server token"]) { $1 }
            status = SecItemAdd(new as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw Refused(status: status) }
    }
}
