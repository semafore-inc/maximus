import Foundation
import MaximusLink

@testable import MaximusSignIn

/// Where to connect, and with which key.
struct Way {
    let address: String
    let organisation: String
    let app: String
    let keyFile: String
    /// Everything runs on this computer, so the address needs no encryption.
    let isRehearsal: Bool

    typealias Opened = OwnApp
    struct Unusable: Error { let words: String }

    init(_ arguments: [String]) throws(Unusable) {
        var rest = arguments[...]
        isRehearsal = rest.first == "--rehearsal"
        if isRehearsal { rest = rest.dropFirst() }
        guard rest.count == 4 else { throw Unusable(words: "Usage: AppLink [--rehearsal] ADDRESS ORGANISATION APP KEY_FILE") }
        let given = Array(rest)
        (address, organisation, app, keyFile) = (given[0], given[1], given[2], given[3])
    }

    /// The key stays in the memory of this program. The Keychain is never touched.
    @MainActor func open() throws(Unusable) -> Opened {
        guard let text = try? String(contentsOfFile: keyFile, encoding: .utf8) else { throw Unusable(words: "The file with the key cannot be read.") }
        let keys = MemoryAppKeys()
        let own = OwnApp(keys: keys, former: MemoryFormerKeys())
        if isRehearsal {
            keys.save(try madeUp(text))
            own.look()
        } else if !own.use(text, address: address, organisation: organisation) {
            throw Unusable(words: Self.fitting(own.problem))
        }
        guard own.about?.app == app else { throw Unusable(words: "The key is for another app than the one that was named.") }
        return own
    }

    /// The app takes no address without encryption, so a made-up key for this computer goes past that check, and only that one.
    private func madeUp(_ text: String) throws(Unusable) -> AppKey {
        let key: AppKey
        do { key = try AppKey(pasted: text, address: "https://api.example.com", organisation: organisation, now: .now) } catch {
            throw Unusable(words: Self.fitting(error.words))
        }
        guard let place = HostedService(address), place.isThisComputer else { throw Unusable(words: "A rehearsal only runs on this computer.") }
        let old = key.about
        return AppKey(
            about: .init(address: place.address, organisation: old.organisation, app: old.app, id: old.id, ends: old.ends), token: key.token)
    }

    /// The app speaks of its clipboard.
    private static func fitting(_ words: String?) -> String { (words ?? "The key cannot be used.").replacingOccurrences(of: "clipboard", with: "file") }
}
