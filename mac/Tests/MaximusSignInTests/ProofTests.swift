import CryptoKit
import Foundation
import Testing

@testable import MaximusSignIn

struct ProofTests {
    @Test func signsOneRequestForOneService() throws {
        let key = try MemoryKeys().make()
        let now = Date(timeIntervalSince1970: 1_800_000_000.7)
        let proof = try Proof.make(for: "POST /v1/connect", at: hosted, with: key, now: now)
        let parts = proof.split(separator: ".").map(String.init)
        let asked = FakeService.Asked(act: "", body: [:], credential: proof)
        #expect(asked.head["alg"] as? String == "ES256")
        #expect(asked.head["kid"] as? String == key.device)
        #expect(asked.claims["aud"] as? String == "https://sign-in.example.com")
        #expect(asked.claims["act"] as? String == "POST /v1/connect")
        #expect(asked.claims["iat"] as? Int == 1_800_000_000)
        #expect(asked.claims["exp"] as? Int == 1_800_000_060)
        #expect((asked.claims["jti"] as? String)?.count == 22)
        let signature = try P256.Signing.ECDSASignature(rawRepresentation: try #require(Data(base64URL: parts[2])))
        let open = try P256.Signing.PublicKey(rawRepresentation: key.publicKey)
        #expect(open.isValidSignature(signature, for: Data("\(parts[0]).\(parts[1])".utf8)))
    }

    @Test func noTwoProofsAreTheSame() throws {
        let key = try MemoryKeys().make()
        let names = try (0..<50).map { _ in
            FakeService.Asked(act: "", body: [:], credential: try Proof.make(for: "GET /", at: hosted, with: key, now: .now)).claims["jti"] as? String
        }
        #expect(Set(names).count == 50)
    }

    /// The numbers of the service's own rule: RFC 7638 for a point that is known.
    @Test func theNameOfADeviceIsTheThumbprintOfItsKey() {
        struct Known: DeviceKey {
            let publicKey = Data(repeating: 0, count: 32) + Data(repeating: 0xFF, count: 32)
            func sign(_ data: Data) throws -> Data { data }
        }
        let x = String(repeating: "A", count: 43), y = String(repeating: "_", count: 42) + "8"
        #expect(Known().jwk == ["kty": "EC", "crv": "P-256", "x": x, "y": y])
        let text = "{\"crv\":\"P-256\",\"kty\":\"EC\",\"x\":\"\(x)\",\"y\":\"\(y)\"}"
        #expect(Known().device == Data(SHA256.hash(data: Data(text.utf8))).base64URL)
        #expect(Known().device.count == 43)
    }

    /// The same rule as in scripts/tests/real.py. A Mac of somebody that works for GitHub is not thrown away.
    private static let isThrownAway = {
        let environment = ProcessInfo.processInfo.environment
        return environment["GITHUB_ACTIONS"] == "true" && environment["RUNNER_ENVIRONMENT"] == "github-hosted"
    }()

    /// Nothing is saved: the chip makes a key and forgets it. But it answers only while the Mac is unlocked, and until then this
    /// waits for ever. So never on a Mac that somebody uses.
    @Test(.enabled(if: SecureEnclave.isAvailable && isThrownAway)) func theChipOfThisMacSigns() throws {
        let key = try KeychainKeys(service: "https://nowhere.example", hasEnclave: true).make()
        let signature = try P256.Signing.ECDSASignature(rawRepresentation: key.sign(Data("words".utf8)))
        #expect(try P256.Signing.PublicKey(rawRepresentation: key.publicKey).isValidSignature(signature, for: Data("words".utf8)))
    }

    @Test func theKeychainIsAskedToKeepAKeyToItself() {
        let keys = KeychainKeys(service: "https://one.example", hasEnclave: false)
        // Not inside `kSecPrivateKeyAttrs`, where macOS does not obey it.
        #expect(keys.newKey[kSecAttrIsExtractable as String] as? Bool == false)
        #expect(keys.newKey[kSecAttrIsPermanent as String] as? Bool == true)
        let entry = KeychainKeys(service: "https://one.example", hasEnclave: true).entry
        #expect(entry[kSecAttrSynchronizable as String] as? Bool == false)
        #expect(entry[kSecAttrAccount as String] as? String == "https://one.example")
    }
}

struct HostedServiceTests {
    @Test(arguments: [
        ("https://sign-in.example.com", "https://sign-in.example.com"), (" https://Sign-In.example.com/ \n", "https://sign-in.example.com"),
        ("https://example.com:8443", "https://example.com:8443"), ("http://127.0.0.1:8770", "http://127.0.0.1:8770"), ("http://localhost:1", "http://localhost:1"),
    ]) func takes(_ typed: String, _ address: String) { #expect(HostedService(typed)?.address == address) }

    @Test(arguments: [
        "", " ", "http://example.com", "example.com", "https://", "https://me@example.com", "https://example.com/path", "https://example.com?a=b",
        "https://example.com#a", "ftp://example.com", "http://127.0.0.1.example.com",
    ]) func refuses(_ typed: String) { #expect(HostedService(typed) == nil) }

    @Test func anAppWithoutTheSettingHasNoService() { #expect(HostedService.shipped(with: Bundle(for: FakeService.self)) == nil) }

    @Test func trustsOnlyPagesThatNobodyCanListenInOn() {
        #expect(hosted.trusts(page: URL(string: "https://id.example.com/a?b=c")!))
        for page in ["http://id.example.com", "http://127.0.0.1/a", "file:///etc/passwd", "https://a@id.example.com", "maximus://x"] {
            #expect(!hosted.trusts(page: URL(string: page)!))
        }
        let local = HostedService("http://127.0.0.1:8770")!
        #expect(local.trusts(page: URL(string: "http://127.0.0.1:1/authorize")!))
        #expect(!local.trusts(page: URL(string: "http://id.example.com")!))
    }
}
