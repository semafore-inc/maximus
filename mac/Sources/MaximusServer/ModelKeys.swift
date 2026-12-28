import Foundation
import MaximusKit
import MaximusLink
import Security

/// Keeps a key for each place that wants one.
protocol ModelKeyKeeping: Sendable {
    func key(for owner: String) throws -> ModelKey?
    /// Whether there is one, without reading it, so that macOS asks nothing.
    func has(for owner: String) -> Bool
    /// Nothing for `key` removes the saved one.
    func save(_ key: ModelKey?, for owner: String) throws
}

extension ModelChoice {
    /// The place that the key belongs to. A key never goes to another one.
    var keyOwner: String {
        switch self {
        case .hosted: "openrouter.ai"
        case .own(let own): own.origin
        }
    }
}

/// The person's login Keychain. The entry is not copied to their other devices.
struct KeychainModelKeys: ModelKeyKeeping {
    struct Refused: Error, LocalizedError, Equatable {
        let status: OSStatus
        var errorDescription: String? { "The Keychain said no: \(SecCopyErrorMessageString(status, nil) as String? ?? "error \(status)")" }
    }

    static let service = "inc.semafore.maximus.model-key"

    static func entry(for owner: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: owner,
            kSecAttrSynchronizable as String: false,
        ]
    }

    func key(for owner: String) throws -> ModelKey? {
        var query = Self.entry(for: owner)
        query[kSecReturnData as String] = true
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = found as? Data else { throw Refused(status: status) }
        return try ModelKey(String(decoding: data, as: UTF8.self))
    }

    func has(for owner: String) -> Bool { SecItemCopyMatching(Self.entry(for: owner) as CFDictionary, nil) == errSecSuccess }

    func save(_ key: ModelKey?, for owner: String) throws {
        let entry = Self.entry(for: owner)
        guard let key else {
            let status = SecItemDelete(entry as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw Refused(status: status) }
            return
        }
        let value = [kSecValueData as String: Data(key.reveal().utf8)]
        var status = SecItemUpdate(entry as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound {
            let new = entry.merging(value) { $1 }.merging([kSecAttrLabel as String: "Maximus: key for \(owner)"]) { $1 }
            status = SecItemAdd(new as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw Refused(status: status) }
    }
}

/// In memory only. For tests, which must not touch the person's Keychain.
final class MemoryModelKeys: ModelKeyKeeping, @unchecked Sendable {
    private let lock = NSLock()
    private var keys: [String: ModelKey] = [:]
    func key(for owner: String) -> ModelKey? { lock.withLock { keys[owner] } }
    func has(for owner: String) -> Bool { key(for: owner) != nil }
    func save(_ key: ModelKey?, for owner: String) { lock.withLock { keys[owner] = key } }
}
