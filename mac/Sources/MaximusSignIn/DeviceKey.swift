import CryptoKit
import Foundation

/// The key of this Mac. Its private half never leaves the place where it was made.
public protocol DeviceKey: Sendable {
    /// Both halves of the point, 64 bytes.
    var publicKey: Data { get }
    /// Signs with ES256. 64 bytes, as a web token wants them.
    func sign(_ data: Data) throws -> Data
}

/// Where the key is kept.
public protocol KeyKeeping: Sendable {
    /// Whether there is one. Never makes macOS ask the person anything.
    func hasKey() throws -> Bool
    func key() throws -> (any DeviceKey)?
    /// A new one. It replaces any other, and counts only after `keep`.
    func make() throws -> any DeviceKey
    func keep(_ key: any DeviceKey) throws
    func remove() throws
}

extension DeviceKey {
    /// The public half, as the service takes it.
    var jwk: [String: String] {
        ["kty": "EC", "crv": "P-256", "x": publicKey.prefix(32).base64URL, "y": publicKey.suffix(32).base64URL]
    }

    /// The name of this device: the thumbprint of its key (RFC 7638).
    var device: String {
        let text = #"{"crv":"P-256","kty":"EC","x":"\#(publicKey.prefix(32).base64URL)","y":"\#(publicKey.suffix(32).base64URL)"}"#
        return Data(SHA256.hash(data: Data(text.utf8))).base64URL
    }
}

extension Data {
    var base64URL: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// From the generator that macOS keeps for keys.
    static func random(_ count: Int) -> Data { SymmetricKey(size: .init(bitCount: count * 8)).withUnsafeBytes { Data($0) } }
}

/// In memory only. For tests and pictures, which must not touch the person's Keychain.
public final class MemoryKeys: KeyKeeping, @unchecked Sendable {
    public struct Refused: Error { public init() {} }
    private struct Key: DeviceKey {
        let key = P256.Signing.PrivateKey()
        var publicKey: Data { key.publicKey.rawRepresentation }
        func sign(_ data: Data) throws -> Data { try key.signature(for: data).rawRepresentation }
    }
    private let lock = NSLock()
    private var kept: (any DeviceKey)?
    private var refuses = false
    private var refusesToRemove = false
    private var isUnreadable = false
    public init(hasKey: Bool = false) { kept = hasKey ? Key() : nil }

    /// As when the person says no to macOS.
    public func refuse(_ refuses: Bool = true) { lock.withLock { self.refuses = refuses } }
    /// The entry is there, but nothing can be done with it.
    func spoil() { lock.withLock { isUnreadable = true } }
    func refuseToRemove() { lock.withLock { refusesToRemove = true } }
    private func ask<Value>(_ what: () -> Value) throws -> Value {
        try lock.withLock {
            guard !refuses else { throw Refused() }
            return what()
        }
    }
    public func hasKey() throws -> Bool { try ask { kept != nil } }
    public func key() throws -> (any DeviceKey)? {
        guard !lock.withLock({ isUnreadable }) else { throw Refused() }
        return try ask { kept }
    }
    public func make() throws -> any DeviceKey { try ask { Key() } }
    public func keep(_ key: any DeviceKey) throws { try ask { kept = key } }
    public func remove() throws {
        guard !lock.withLock({ refusesToRemove }) else { throw Refused() }
        try ask { (kept, isUnreadable) = (nil, false) }
    }
}
