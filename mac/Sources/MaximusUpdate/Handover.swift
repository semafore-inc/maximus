import Foundation
import Security

/// Passes saved sign-ins to the next version, so that an update does not ask for the password of the Mac.
///
/// The login keychain ties an entry to the exact build that saved it, unless Apple vouches for the developer. Another
/// build may neither read nor delete it without the person. So the old version moves its entries into a small keychain of
/// their own while it quits for an update. There, only our certificate counts. The password of that keychain is random and
/// never saved: it stays open for some minutes, and nobody can open it again after that. The new version starts at once,
/// takes the entries, saves them as its own and deletes the small keychain. What it cannot save goes into another small
/// keychain for the next start. If the Mac restarts in between, the person has to sign in again.
struct Handover {
    /// Where the small keychains are, usually one or none.
    let folder: URL
    /// The names under which the app saves things in the login keychain.
    let services: [String]

    static let ofApp = Handover(ofApp: Bundle.main.bundleIdentifier ?? "unnamed")

    init(folder: URL, services: [String]) { (self.folder, self.services) = (folder, services) }

    /// A trial copy has another identifier than the released app, so neither touches the files of the other.
    init(ofApp identifier: String) {
        self.init(
            folder: URL.applicationSupportDirectory.appending(path: "Maximus/Handover/\(identifier)"),
            services: ["inc.semafore.maximus.server", "inc.semafore.maximus.sign-in", "inc.semafore.maximus.model-key"])
    }

    private struct Entry {
        let service: String, account: String, label: String, secret: Data
        /// What some entries say about the secret, for everybody to read.
        let readable: Data?

        var place: [String: Any] {
            [
                kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                kSecAttrAccount as String: account,
            ]
        }
        var new: [String: Any] {
            let open = readable.map { [kSecAttrGeneric as String: $0] } ?? [:]
            return place.merging([kSecAttrLabel as String: label, kSecValueData as String: secret]) { $1 }.merging(open) { $1 }
        }
    }

    /// Only while the app quits for a new version that starts at once. Returns how many entries were passed on.
    @discardableResult func give(with keychains: any Keychains = SystemKeychains()) -> Int {
        keychains.quietly {
            pack(entries(in: nil), with: keychains) { entry in
                // The entry goes only once there is a copy.
                SecItemDelete(entry.place as CFDictionary) == errSecSuccess
            }
        }
    }

    /// Returns how many entries are now this version's own.
    @discardableResult func take(with keychains: any Keychains = SystemKeychains()) -> Int {
        let files = waiting()
        guard !files.isEmpty else { return 0 }
        defer {
            // macOS leaves a small lock file for each keychain.
            if waiting().isEmpty { try? FileManager.default.removeItem(at: folder) }
        }
        return keychains.quietly { files.reduce(0) { $0 + take(from: $1, with: keychains) } }
    }

    private func take(from file: URL, with keychains: any Keychains) -> Int {
        guard let chain = keychains.openUnlocked(file) else {
            // It is locked, and nobody can open it again.
            keychains.delete(file)
            return 0
        }
        guard let places = places(in: chain) else { return 0 }
        let entries = places.compactMap { entry(at: $0, in: chain) }
        let unsaved = entries.filter { !save($0) }
        let saved = entries.count - unsaved.count
        guard entries.count == places.count else { return saved }
        if unsaved.isEmpty {
            keychains.delete(file)
        } else if saved > 0, pack(unsaved, with: keychains, then: { _ in true }) == unsaved.count {
            // macOS does not let this version delete single entries of the old one. If the saved ones stayed, they would come
            // back after the person removed them.
            keychains.delete(file)
        }
        return saved
    }

    /// Puts entries into a new small keychain. Returns how many are in there and passed `then`.
    private func pack(_ entries: [Entry], with keychains: any Keychains, then: (Entry) -> Bool) -> Int {
        guard !entries.isEmpty else { return 0 }
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        } catch { return 0 }
        let file = folder.appending(path: "\(UUID().uuidString).keychain-db")
        guard let chain = keychains.make(file) else { return 0 }
        let packed = entries.count { entry in
            let copy = entry.new.merging([kSecUseKeychain as String: chain]) { $1 }
            return SecItemAdd(copy as CFDictionary, nil) == errSecSuccess && then(entry)
        }
        if packed == 0 { keychains.delete(file) }
        return packed
    }

    /// The newest first, because an entry that is already there wins.
    private func waiting() -> [URL] {
        let key = URLResourceKey.creationDateKey
        let files = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [key])) ?? []
        func made(_ file: URL) -> Date { (try? file.resourceValues(forKeys: [key]))?.creationDate ?? .distantPast }
        return files.filter { $0.pathExtension == "keychain-db" }.sorted { made($0) > made($1) }
    }

    private func save(_ entry: Entry) -> Bool {
        let status = SecItemAdd(entry.new as CFDictionary, nil)
        // Saved at an earlier start, or the person has signed in again since. That one is the newer one.
        return status == errSecSuccess || status == errSecDuplicateItem && self.entry(at: entry.place, in: nil) != nil
    }

    /// The entries that this build may read.
    private func entries(in chain: SecKeychain?) -> [Entry] {
        (places(in: chain) ?? []).compactMap { entry(at: $0, in: chain) }
    }

    /// Where entries are, also those that this build may not read. Nothing if macOS does not say.
    private func places(in chain: SecKeychain?) -> [[String: Any]]? {
        var places: [[String: Any]] = []
        for service in services {
            let all: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                kSecMatchLimit as String: kSecMatchLimitAll, kSecReturnAttributes as String: true,
            ]
            var found: CFTypeRef?
            let status = SecItemCopyMatching(within(chain, all) as CFDictionary, &found)
            if status == errSecItemNotFound { continue }
            guard status == errSecSuccess, let items = found as? [[String: Any]] else { return nil }
            places += items.map { item in
                [
                    kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                    kSecAttrAccount as String: item[kSecAttrAccount as String] as? String ?? "",
                ]
            }
        }
        return places
    }

    /// macOS gives out the secrets one at a time only.
    private func entry(at place: [String: Any], in chain: SecKeychain?) -> Entry? {
        let one = place.merging([kSecReturnData as String: true, kSecReturnAttributes as String: true]) { $1 }
        var found: CFTypeRef?
        guard SecItemCopyMatching(within(chain, one) as CFDictionary, &found) == errSecSuccess, let item = found as? [String: Any],
            let secret = item[kSecValueData as String] as? Data, let service = item[kSecAttrService as String] as? String,
            let account = item[kSecAttrAccount as String] as? String
        else { return nil }
        return Entry(
            service: service, account: account, label: item[kSecAttrLabel as String] as? String ?? service, secret: secret,
            readable: item[kSecAttrGeneric as String] as? Data)
    }

    private func within(_ chain: SecKeychain?, _ query: [String: Any]) -> [String: Any] {
        guard let chain else { return query }
        return query.merging([kSecMatchSearchList as String: [chain]]) { $1 }
    }
}

/// Keychains in files of their own. Apple calls these functions deprecated and has nothing in their place for an app
/// without a team. They are behind a protocol so that this is said here once, and not as a warning in every build.
protocol Keychains {
    /// Runs `work` without letting macOS ask the person anything.
    func quietly<Result>(_ work: () -> Result) -> Result
    func make(_ file: URL) -> SecKeychain?
    /// Nothing if it is locked or no keychain at all.
    func openUnlocked(_ file: URL) -> SecKeychain?
    func delete(_ file: URL)
}

struct SystemKeychains: Keychains {
    @available(macOS, deprecated: 12)
    func quietly<Result>(_ work: () -> Result) -> Result {
        var isAllowed = DarwinBoolean(true)
        SecKeychainGetUserInteractionAllowed(&isAllowed)
        SecKeychainSetUserInteractionAllowed(false)
        defer { SecKeychainSetUserInteractionAllowed(isAllowed.boolValue) }
        return work()
    }

    @available(macOS, deprecated: 12)
    func make(_ file: URL) -> SecKeychain? {
        var password = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, password.count, &password) == errSecSuccess else { return nil }
        // macOS adds a new keychain to the person's list. It has no business there.
        var list: CFArray?
        guard SecKeychainCopySearchList(&list) == errSecSuccess, let list else { return nil }
        var chain: SecKeychain?
        let status = SecKeychainCreate(file.path, UInt32(password.count), password, false, nil, &chain)
        SecKeychainSetSearchList(list)
        guard status == errSecSuccess, let chain, chmod(file.path, 0o600) == 0 else {
            delete(file)
            return nil
        }
        return chain
    }

    @available(macOS, deprecated: 12)
    func openUnlocked(_ file: URL) -> SecKeychain? {
        var chain: SecKeychain?
        var state = SecKeychainStatus()
        guard SecKeychainOpen(file.path, &chain) == errSecSuccess, SecKeychainGetStatus(chain, &state) == errSecSuccess,
            state & kSecUnlockStateStatus != 0
        else { return nil }
        return chain
    }

    @available(macOS, deprecated: 12)
    func delete(_ file: URL) {
        var chain: SecKeychain?
        if FileManager.default.fileExists(atPath: file.path), SecKeychainOpen(file.path, &chain) == errSecSuccess { SecKeychainDelete(chain) }
        try? FileManager.default.removeItem(at: file)
    }
}
