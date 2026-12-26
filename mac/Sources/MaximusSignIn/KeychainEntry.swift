import Foundation
import Security

/// One entry of the person's login Keychain: a secret, and a readable part that is only for showing. It is not copied to their
/// other devices.
///
/// Each entry has a list of programs that may read the secret. The readable part has no such protection, so nothing may rely on it.
struct KeychainEntry: Sendable {
    struct Refused: Error, Equatable { let status: OSStatus }
    /// macOS keeps an entry that is in the way, so nothing was changed.
    struct Stays: Error, Equatable { let status: OSStatus }

    let service: String
    let account: String
    let label: String

    var place: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account,
            kSecAttrSynchronizable as String: false,
        ]
    }

    private func read(_ what: CFString) throws -> Any? {
        var found: CFTypeRef?
        let status = SecItemCopyMatching(place.merging([what as String: true]) { $1 } as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let found else { throw Refused(status: status) }
        return found
    }

    /// Never makes macOS ask the person anything.
    func readable() throws -> Data? {
        guard let found = try read(kSecReturnAttributes) else { return nil }
        guard let data = (found as? [String: Any])?[kSecAttrGeneric as String] as? Data else { throw Refused(status: errSecDecode) }
        return data
    }

    func secret() throws -> Data? {
        guard let found = try read(kSecReturnData) else { return nil }
        guard let data = found as? Data else { throw Refused(status: errSecDecode) }
        return data
    }

    /// Always a new entry. An old one would keep its list of programs, and this one may be missing there.
    func save(secret: Data, readable: Data) throws {
        try remove()
        let new = place.merging([
            kSecAttrLabel as String: label, kSecAttrGeneric as String: readable, kSecValueData as String: secret,
        ]) { $1 }
        let status = SecItemAdd(new as CFDictionary, nil)
        guard status == errSecSuccess else { throw Refused(status: status) }
    }

    /// macOS lets only the program that made an entry delete it. After an update that can be another one.
    func remove() throws {
        let status = SecItemDelete(place as CFDictionary)
        if status == errSecInvalidOwnerEdit { throw Stays(status: status) }
        guard status == errSecSuccess || status == errSecItemNotFound else { throw Refused(status: status) }
    }
}
