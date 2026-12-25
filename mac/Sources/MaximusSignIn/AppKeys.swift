import Foundation
import MaximusLink
import Security

/// Keeps the one key of the person's own app.
public protocol AppKeyKeeping: Sendable {
    /// What is known about it. Never makes macOS ask the person anything.
    func about() throws -> AppKey.About?
    func key() throws -> AppKey?
    /// Replaces any other.
    func save(_ key: AppKey) throws
    func remove() throws
}

/// In memory only. For tests and pictures, which must not touch the person's Keychain.
public final class MemoryAppKeys: AppKeyKeeping, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: AppKey?
    public init() {}
    public func about() -> AppKey.About? { key()?.about }
    public func key() -> AppKey? { lock.withLock { kept } }
    public func save(_ key: AppKey) { lock.withLock { kept = key } }
    public func remove() { lock.withLock { kept = nil } }
}

/// The person's login Keychain. The entry is not copied to their other devices.
public struct KeychainAppKeys: AppKeyKeeping {
    private struct Kept: Codable { let about: AppKey.About, token: String }

    public init() {}

    static var entry: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "inc.semafore.maximus.app-key",
            kSecAttrAccount as String: "own app", kSecAttrSynchronizable as String: false,
        ]
    }

    /// The part that anybody may read is only for showing. A connection uses what is locked up with the key, so that no
    /// other program can send the key to another address.
    static func values(for key: AppKey) throws -> [String: Any] {
        [
            kSecAttrGeneric as String: try JSONEncoder().encode(key.about),
            kSecValueData as String: try JSONEncoder().encode(Kept(about: key.about, token: key.token.reveal())),
        ]
    }

    static func key(from data: Data) throws -> AppKey {
        let kept = try JSONDecoder().decode(Kept.self, from: data)
        return AppKey(about: kept.about, token: try ServerToken(kept.token))
    }

    private func read(_ what: CFString) throws -> Any? {
        var found: CFTypeRef?
        let status = SecItemCopyMatching(Self.entry.merging([what as String: true]) { $1 } as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let found else { throw KeychainKeys.Refused(status: status) }
        return found
    }

    public func about() throws -> AppKey.About? {
        guard let found = try read(kSecReturnAttributes) else { return nil }
        guard let data = (found as? [String: Any])?[kSecAttrGeneric as String] as? Data else { throw KeychainKeys.Refused(status: errSecDecode) }
        return try JSONDecoder().decode(AppKey.About.self, from: data)
    }

    public func key() throws -> AppKey? {
        guard let found = try read(kSecReturnData) else { return nil }
        guard let data = found as? Data else { throw KeychainKeys.Refused(status: errSecDecode) }
        return try Self.key(from: data)
    }

    public func save(_ key: AppKey) throws {
        let values = try Self.values(for: key)
        var status = SecItemUpdate(Self.entry as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            let new = Self.entry.merging(values) { $1 }.merging([kSecAttrLabel as String: "Maximus key for your app at Semafore"]) { $1 }
            status = SecItemAdd(new as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw KeychainKeys.Refused(status: status) }
    }

    public func remove() throws {
        let status = SecItemDelete(Self.entry as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw KeychainKeys.Refused(status: status) }
    }
}
