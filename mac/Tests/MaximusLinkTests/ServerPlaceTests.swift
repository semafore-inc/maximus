import Foundation
@testable import MaximusLink
import Security
import Testing

struct ServerPlaceTests {
    @Test(arguments: [
        ("maximus.example.com", "wss://maximus.example.com/agent"),
        ("  Maximus.Example.com/ ", "wss://maximus.example.com/agent"),
        ("wss://maximus.example.com/agent", "wss://maximus.example.com/agent"),
        ("https://maximus.example.com:8443", "wss://maximus.example.com:8443/agent"),
        ("maximus.example.com/other/path", "wss://maximus.example.com/other/path"),
        ("localhost", "ws://localhost:8765/agent"),
        ("127.0.0.1:9000", "ws://127.0.0.1:9000/agent"),
        ("ws://127.0.0.1:8765/agent", "ws://127.0.0.1:8765/agent"),
        ("http://localhost:8765", "ws://localhost:8765/agent"),
        ("ws://[::1]:8765", "ws://[::1]:8765/agent"),
        ("wss://localhost:8765", "wss://localhost:8765/agent"),
    ])
    func anAddressMeansOneUrl(typed: String, url: String) throws {
        #expect(try ServerPlace(typed).url.absoluteString == url)
    }

    /// The token, the screen and the voice could be read on the way.
    @Test(arguments: [
        "ws://maximus.example.com", "http://192.168.1.20:8765", "ws://localhost.example.com", "ws://127.0.0.1.example.com",
        "ws://0.0.0.0:8765", "ws://127.1:8765", "ws://my-mac.local:8765", "ws://[::2]:8765",
    ])
    func anUnencryptedAddressElsewhereIsRefused(typed: String) {
        #expect(throws: ServerPlace.Problem.notEncrypted) { try ServerPlace(typed) }
    }

    @Test(arguments: ["", "   ", "ftp://example.com", "wss://", "two words", "wss://example.com:99999", "https://exa mple.com"])
    func whatIsNoAddressIsRefused(typed: String) {
        #expect(throws: ServerPlace.Problem.self) { try ServerPlace(typed) }
    }

    /// An address is saved and shown. A password or a token in it would be too.
    @Test(arguments: ["wss://me:secret@example.com", "wss://example.com/agent?token=secret", "wss://example.com/agent#secret", "me@example.com"])
    func nothingSecretFitsIntoAnAddress(typed: String) {
        #expect(throws: ServerPlace.Problem.hasMore) { try ServerPlace(typed) }
    }

    @Test func thisComputerIsKnownByItsAddress() throws {
        #expect(try ServerPlace("localhost").isThisComputer)
        #expect(try ServerPlace("127.0.0.1:1").isThisComputer)
        #expect(try !ServerPlace("example.com").isThisComputer)
        #expect(try ServerPlace("localhost").words == "this Mac")
        #expect(try ServerPlace("example.com:8443").words == "example.com:8443")
        #expect(ServerPlace.thisMac.url.absoluteString == "ws://127.0.0.1:8765/agent")
    }

    @Test func aTokenNeverShowsItself() throws {
        let token = try ServerToken("made-up-token-for-this-test")
        #expect(!"\(token)".contains("made-up") && !String(reflecting: token).contains("made-up"))
        var dumped = ""
        dump(token, to: &dumped)
        #expect(!dumped.contains("made-up"))
        #expect(token.reveal() == "made-up-token-for-this-test")
    }

    @Test func aTokenIsOneLineOfPlainCharacters() throws {
        #expect(try ServerToken("  abc.DEF-123~\n").reveal() == "abc.DEF-123~")
        for wrong in ["", " ", "two words", "a\r\nHost: evil", "ünsafe", "base64+/="] {
            #expect(throws: ServerToken.Unusable.self) { try ServerToken(wrong) }
        }
    }

    @Test func aTokenThatCannotBeUsedSaysWhy() {
        func words(_ typed: String) -> String {
            do {
                _ = try ServerToken(typed)
                return ""
            } catch { return error.words }
        }
        for (typed, sign) in [("made/up", "/"), ("made-up==", "="), ("made:up", ":")] {
            #expect(words(typed).contains("“\(sign)”") && words(typed).contains("openssl rand -hex 32"))
            #expect(!words(typed).contains("made"), "nothing else of it is shown")
        }
        #expect(words("two words").contains("space") && words("two\nlines").contains("line"))
        #expect(words("ünsafe") != words("two words") && !words("ünsafe").contains("ü"))
        #expect(!words("").isEmpty)
        // What SELF_HOSTING.md tells people to make, and "+", which many makers of tokens use.
        #expect(words(String(repeating: "0123456789abcdef", count: 4)).isEmpty && words("made+up").isEmpty)
    }

    @Test func aTokenBelongsToOneAddress() throws {
        let store: any TokenStoring = MemoryTokens()
        let here = try ServerPlace("example.com"), there = try ServerPlace("example.org")
        try store.save(ServerToken("made-up-one"), for: here)
        #expect(try store.token(for: here)?.reveal() == "made-up-one")
        #expect(try store.token(for: there) == nil)
        #expect(try store.token(for: ServerPlace("example.com/other")) != nil, "the same server")
        #expect(try store.token(for: ServerPlace("example.com:8443")) == nil)
        try store.save(nil, for: here)
        #expect(try store.token(for: here) == nil)
    }

    /// Only the request is looked at. The real Keychain is never touched by a test.
    @Test func theKeychainEntryStaysOnThisMac() throws {
        let entry = KeychainTokens.entry(for: try ServerPlace("example.com"))
        #expect(entry[kSecAttrAccount as String] as? String == "example.com:443")
        #expect(entry[kSecAttrSynchronizable as String] as? Bool == false)
        #expect(entry[kSecClass as String] as? String == kSecClassGenericPassword as String)
    }
}
