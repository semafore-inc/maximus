// Saves, passes on and reads secrets for test_handover.py, with the code of the app. It stops at once if it would reach the
// keychain of the person at this Mac.
import Foundation
import Security

@main struct Program {
    static func main() {
        let words = CommandLine.arguments
        guard let home = ProcessInfo.processInfo.environment["TEST_HOME"], home.contains("maximus-test."), !real(home).isEmpty,
            real(NSHomeDirectory()) == real(home), real(defaultKeychain()).hasPrefix(real(home) + "/")
        else {
            print("wrong keychain:", NSHomeDirectory(), defaultKeychain())
            exit(3)
        }
        let service = words[2]
        let handover = Handover(folder: URL(fileURLWithPath: words[3]), services: [service])
        func entry(_ account: String) -> [String: Any] {
            [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account]
        }
        SecKeychainSetUserInteractionAllowed(false)
        switch words[1] {
        case "save":
            for account in words[4...] {
                let new = entry(account).merging([
                    kSecValueData as String: Data("secret of \(account)".utf8), kSecAttrLabel as String: "Label of \(account)",
                    kSecAttrGeneric as String: Data("about \(account)".utf8),
                ]) { $1 }
                print(SecItemAdd(new as CFDictionary, nil))
            }
        case "delete":
            for account in words[4...] { print(SecItemDelete(entry(account) as CFDictionary)) }
        case "give": print(handover.give())
        case "take": print(handover.take())
        default:
            for account in words[4...] {
                var found: CFTypeRef?
                let wanted = entry(account).merging([kSecReturnData as String: true, kSecReturnAttributes as String: true]) { $1 }
                let status = SecItemCopyMatching(wanted as CFDictionary, &found)
                let item = found as? [String: Any]
                let secret = (item?[kSecValueData as String] as? Data).map { String(decoding: $0, as: UTF8.self) }
                let about = (item?[kSecAttrGeneric as String] as? Data).map { String(decoding: $0, as: UTF8.self) }
                print(status, secret ?? "-", item?[kSecAttrLabel as String] as? String ?? "-", about ?? "-")
            }
        }
    }

    /// Without links, such as from /var to /private/var.
    static func real(_ path: String) -> String {
        guard let real = realpath(path, nil) else { return "" }
        defer { free(real) }
        return String(cString: real)
    }

    static func defaultKeychain() -> String {
        var chain: SecKeychain?
        var length = UInt32(1024)
        var path = [CChar](repeating: 0, count: 1025)
        guard SecKeychainCopyDefault(&chain) == errSecSuccess, SecKeychainGetPath(chain, &length, &path) == errSecSuccess else { return "" }
        return String(decoding: path.prefix(Int(length)).map(UInt8.init), as: UTF8.self)
    }
}
