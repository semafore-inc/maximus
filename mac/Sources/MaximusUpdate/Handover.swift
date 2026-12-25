import Foundation
import Security

/// Passes saved sign-ins to the next version, so that an update does not ask for the password of the Mac.
///
/// The login keychain ties an entry to the exact build that saved it, unless Apple vouches for the developer. Another
/// build may neither read nor delete it without the person. So the old version moves its entries into a small keychain of
/// their own while it quits for an update. There, only our certificate counts. The password of that keychain is random and
/// never saved: it stays open for some minutes, and nobody can open it again after that. The new version starts at once,
/// takes the entries, saves them as its own and deletes the small keychain. If the Mac restarts in between, the person has
/// to sign in again.
struct Handover {
    /// The small keychain.
    let file: URL
    /// The names under which the app saves things in the login keychain.
    let services: [String]

    static let ofApp = Handover(
        file: URL.applicationSupportDirectory.appending(path: "Maximus/Handover.keychain-db"),
        services: ["inc.semafore.maximus.server", "inc.semafore.maximus.sign-in"])

    private struct Entry {
        let service: String, account: String, label: String, secret: Data

        var place: [String: Any] {
            [
                kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                kSecAttrAccount as String: account,
            ]
        }
        var new: [String: Any] { place.merging([kSecAttrLabel as String: label, kSecValueData as String: secret]) { $1 } }
    }

    /// Only while the app quits for a new version that starts at once. Returns how many entries were passed on.
    @discardableResult func give(with keychains: any Keychains = SystemKeychains()) -> Int {
        keychains.quietly {
            keychains.delete(file)
            let entries = entries(in: nil)
            guard !entries.isEmpty else { return 0 }
            do {
                try FileManager.default.createDirectory(
                    at: file.deletingLastPathComponent(), withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            } catch { return 0 }
            guard let chain = keychains.make(file) else { return 0 }
            let given = entries.count { entry in
                let copy = entry.new.merging([kSecUseKeychain as String: chain]) { $1 }
                // The entry goes only once there is a copy.
                return SecItemAdd(copy as CFDictionary, nil) == errSecSuccess && SecItemDelete(entry.place as CFDictionary) == errSecSuccess
            }
            if given == 0 { keychains.delete(file) }
            return given
        }
    }

    /// Returns how many entries are now this version's own.
    @discardableResult func take(with keychains: any Keychains = SystemKeychains()) -> Int {
        guard FileManager.default.fileExists(atPath: file.path) else { return 0 }
        return keychains.quietly {
            defer { keychains.delete(file) }
            guard let chain = keychains.open(file) else { return 0 }
            return entries(in: chain).count { SecItemAdd($0.new as CFDictionary, nil) == errSecSuccess }
        }
    }

    private func entries(in chain: SecKeychain?) -> [Entry] {
        let place: [String: Any] = chain.map { [kSecMatchSearchList as String: [$0]] } ?? [:]
        return services.flatMap { service -> [Entry] in
            let all = place.merging([
                kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                kSecMatchLimit as String: kSecMatchLimitAll, kSecReturnAttributes as String: true,
            ]) { $1 }
            var found: CFTypeRef?
            guard SecItemCopyMatching(all as CFDictionary, &found) == errSecSuccess else { return [] }
            // macOS gives out the secrets one at a time only.
            return (found as? [[String: Any]] ?? []).compactMap { item in
                guard let account = item[kSecAttrAccount as String] as? String else { return nil }
                let one = place.merging([
                    kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                    kSecAttrAccount as String: account, kSecReturnData as String: true,
                ]) { $1 }
                var secret: CFTypeRef?
                guard SecItemCopyMatching(one as CFDictionary, &secret) == errSecSuccess, let secret = secret as? Data else { return nil }
                return Entry(service: service, account: account, label: item[kSecAttrLabel as String] as? String ?? service, secret: secret)
            }
        }
    }
}

/// Keychains in files of their own. Apple calls these functions deprecated and has nothing in their place for an app
/// without a team. They are behind a protocol so that this is said here once, and not as a warning in every build.
protocol Keychains {
    /// Runs `work` without letting macOS ask the person anything.
    func quietly<Result>(_ work: () -> Result) -> Result
    func make(_ file: URL) -> SecKeychain?
    func open(_ file: URL) -> SecKeychain?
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
    func open(_ file: URL) -> SecKeychain? {
        var chain: SecKeychain?
        return SecKeychainOpen(file.path, &chain) == errSecSuccess ? chain : nil
    }

    @available(macOS, deprecated: 12)
    func delete(_ file: URL) {
        if FileManager.default.fileExists(atPath: file.path), let chain = open(file) { SecKeychainDelete(chain) }
        try? FileManager.default.removeItem(at: file)
    }
}
