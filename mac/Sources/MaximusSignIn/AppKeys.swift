import Foundation
import MaximusLink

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

/// The person's login Keychain.
public struct KeychainAppKeys: AppKeyKeeping {
    private struct Kept: Codable { let about: AppKey.About, token: String }

    static let entry = KeychainEntry(service: "inc.semafore.maximus.app-key", account: "own app", label: "Maximus key for your app at Semafore")

    public init() {}

    /// The part that anybody may read is only for showing. A connection uses what is locked up with the key, so that no
    /// other program can send the key to another address.
    static func values(for key: AppKey) throws -> (readable: Data, secret: Data) {
        (try JSONEncoder().encode(key.about), try JSONEncoder().encode(Kept(about: key.about, token: key.token.reveal())))
    }

    static func key(from data: Data) throws -> AppKey {
        let kept = try JSONDecoder().decode(Kept.self, from: data)
        return AppKey(about: kept.about, token: try ServerToken(kept.token))
    }

    public func about() throws -> AppKey.About? { try Self.entry.readable().map { try JSONDecoder().decode(AppKey.About.self, from: $0) } }
    public func key() throws -> AppKey? { try Self.entry.secret().map(Self.key(from:)) }

    public func save(_ key: AppKey) throws {
        let values = try Self.values(for: key)
        try Self.entry.save(secret: values.secret, readable: values.readable)
    }
    public func remove() throws { try Self.entry.remove() }
}

/// Keys that this Mac has or had, and that work at the platform until they run out or somebody revokes them. This is only what
/// names them, so that the person can end one that is gone from here. Never the keys themselves.
public protocol FormerKeeping: AnyObject, Sendable {
    /// When the person last heard that the key runs out.
    var reminded: Date? { get set }
    func load() -> [AppKey.About]
    func save(_ keys: [AppKey.About])
}

public final class MemoryFormerKeys: FormerKeeping, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: [AppKey.About] = []
    private var last: Date?
    public init() {}
    public var reminded: Date? {
        get { lock.withLock { last } }
        set { lock.withLock { last = newValue } }
    }
    public func load() -> [AppKey.About] { lock.withLock { kept } }
    public func save(_ keys: [AppKey.About]) { lock.withLock { kept = keys } }
}

/// With the settings, so that it is still there when Maximus was closed in between.
public final class SavedFormerKeys: FormerKeeping, @unchecked Sendable {
    static let name = "formerAppKeys"
    private let defaults: UserDefaults
    public init(_ defaults: UserDefaults = .standard) { self.defaults = defaults }
    public var reminded: Date? {
        get { defaults.object(forKey: "ownAppReminded") as? Date }
        set { defaults.set(newValue, forKey: "ownAppReminded") }
    }
    public func load() -> [AppKey.About] {
        defaults.data(forKey: Self.name).flatMap { try? JSONDecoder().decode([AppKey.About].self, from: $0) } ?? []
    }
    public func save(_ keys: [AppKey.About]) {
        if keys.isEmpty { defaults.removeObject(forKey: Self.name) } else { defaults.set(try? JSONEncoder().encode(keys), forKey: Self.name) }
    }
}
