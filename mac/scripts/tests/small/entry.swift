// Saves, reads and removes one entry for test_own_key.py, with the code of the app. It stops at once if it would reach the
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
        SecKeychainSetUserInteractionAllowed(false)
        let entry = KeychainEntry(service: words[2], account: "one", label: "Label")
        func text(_ data: Data?) -> String { data.map { String(decoding: $0, as: UTF8.self) } ?? "nothing" }
        do {
            switch words[1] {
            case "save": try entry.save(secret: Data("secret \(words[3])".utf8), readable: Data("about \(words[3])".utf8))
            case "remove": try entry.remove()
            case "about": print(text(try entry.readable()))
            default: print(text(try entry.secret()))
            }
        } catch is KeychainEntry.Stays { print("stays") } catch { print("refused") }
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
