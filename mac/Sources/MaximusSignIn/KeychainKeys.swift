import CryptoKit
import Foundation
import Security

/// The key lives in the Secure Enclave of this Mac. The Keychain only holds what that chip gave out for it, which is of no
/// use on another Mac. A Mac without the chip keeps the key itself in the Keychain, marked so that it cannot be read out.
public struct KeychainKeys: KeyKeeping {
    public struct Refused: Error, Sendable, Equatable { public let status: OSStatus }

    /// A key belongs to one service.
    private let service: String
    private let hasEnclave: Bool

    public init(for service: HostedService) { self.init(service: service.address, hasEnclave: SecureEnclave.isAvailable) }
    init(service: String, hasEnclave: Bool) { (self.service, self.hasEnclave) = (service, hasEnclave) }

    public func hasKey() throws -> Bool {
        let status = SecItemCopyMatching(entry as CFDictionary, nil)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw Refused(status: status) }
        return status == errSecSuccess
    }

    public func key() throws -> (any DeviceKey)? {
        var found: CFTypeRef?
        let wanted = entry.merging([(hasEnclave ? kSecReturnData : kSecReturnRef) as String: true]) { $1 }
        let status = SecItemCopyMatching(wanted as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let found else { throw Refused(status: status) }
        if hasEnclave {
            guard let data = found as? Data else { throw Refused(status: errSecDecode) }
            return EnclaveKey(key: try .init(dataRepresentation: data))
        }
        guard CFGetTypeID(found) == SecKeyGetTypeID() else { throw Refused(status: errSecDecode) }
        return try KeychainKey(found as! SecKey)
    }

    public func make() throws -> any DeviceKey {
        if hasEnclave {
            guard let access = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, .privateKeyUsage, nil)
            else { throw Refused(status: errSecParam) }
            return EnclaveKey(key: try .init(accessControl: access))
        }
        // The Keychain makes it, so that the app never holds the private half.
        try remove()
        var error: Unmanaged<CFError>?
        guard let key = SecKeyCreateRandomKey(newKey as CFDictionary, &error) else { throw Self.refused(error) }
        guard SecKeyCopyExternalRepresentation(key, nil) == nil else {
            try remove()
            throw Refused(status: errSecKeyIsSensitive)
        }
        return try KeychainKey(key)
    }

    public func keep(_ key: any DeviceKey) throws {
        // The other kind has been in the Keychain since it was made.
        guard let key = key as? EnclaveKey else { return }
        try remove()
        let new = entry.merging([
            kSecValueData as String: key.key.dataRepresentation, kSecAttrLabel as String: Self.label,
        ]) { $1 }
        let status = SecItemAdd(new as CFDictionary, nil)
        guard status == errSecSuccess else { throw Refused(status: status) }
    }

    public func remove() throws {
        // Without the chip, the Keychain has the public half as an entry of its own.
        let openHalf = entry.merging([kSecAttrKeyClass as String: kSecAttrKeyClassPublic]) { $1 }
        for one in hasEnclave ? [entry] : [entry, openHalf] {
            let status = SecItemDelete(one as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw Refused(status: status) }
        }
    }

    private static let label = "Maximus sign-in key"
    private static let name = "inc.semafore.maximus.sign-in"
    private var tag: Data { Data("\(Self.name) \(service)".utf8) }

    var entry: [String: Any] {
        guard hasEnclave else {
            return [
                kSecClass as String: kSecClassKey, kSecAttrApplicationTag as String: tag,
                kSecAttrKeyClass as String: kSecAttrKeyClassPrivate,
            ]
        }
        return [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: Self.name,
            kSecAttrAccount as String: service, kSecAttrSynchronizable as String: false,
        ]
    }

    var newKey: [String: Any] {
        [
            kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom, kSecAttrKeySizeInBits as String: 256,
            kSecAttrLabel as String: Self.label, kSecAttrIsPermanent as String: true, kSecAttrApplicationTag as String: tag,
            // Up here. Inside `kSecPrivateKeyAttrs`, macOS takes them without a word and does not obey.
            kSecAttrIsExtractable as String: false, kSecAttrIsSensitive as String: true,
        ]
    }

    static func refused(_ error: Unmanaged<CFError>?) -> Refused {
        Refused(status: (error?.takeRetainedValue()).map { OSStatus(truncatingIfNeeded: CFErrorGetCode($0)) } ?? errSecInternalError)
    }
}

private struct EnclaveKey: DeviceKey {
    let key: SecureEnclave.P256.Signing.PrivateKey
    var publicKey: Data { key.publicKey.rawRepresentation }
    func sign(_ data: Data) throws -> Data { try key.signature(for: data).rawRepresentation }
}

private struct KeychainKey: DeviceKey, @unchecked Sendable {
    // Apple allows a key to be used from any thread.
    private let key: SecKey
    let publicKey: Data

    init(_ key: SecKey) throws {
        var error: Unmanaged<CFError>?
        // 0x04 and then both halves.
        guard let open = SecKeyCopyPublicKey(key), let point = SecKeyCopyExternalRepresentation(open, &error) as Data?,
            point.count == 65
        else { throw KeychainKeys.refused(error) }
        self.key = key
        publicKey = Data(point.dropFirst())
    }

    func sign(_ data: Data) throws -> Data {
        var error: Unmanaged<CFError>?
        guard let der = SecKeyCreateSignature(key, .ecdsaSignatureMessageX962SHA256, data as CFData, &error) as Data?
        else { throw KeychainKeys.refused(error) }
        return try P256.Signing.ECDSASignature(derRepresentation: der).rawRepresentation
    }
}
