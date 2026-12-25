import CryptoKit
import Foundation
import Testing

@testable import MaximusSignIn

struct BrowserSignInTests {
    private func invitation(
        authorize: String = "https://id.example.com/authorize", redirect: String = "maximus://signed-in", method: String = "S256"
    ) -> Invitation {
        Invitation(authorize: authorize, clientID: "maximus desktop+", redirect: redirect, scope: "openid email", method: method)
    }
    private func start(_ invitation: Invitation? = nil) throws -> BrowserSignIn {
        try BrowserSignIn(invitation ?? self.invitation(), at: hosted, for: "the-device")
    }

    @Test func asksWithPKCEAndNamesTheDevice() throws {
        let sign = try start()
        let query = FakePage.query(sign.page)
        #expect(query["response_type"] == "code")
        #expect(query["client_id"] == "maximus desktop+")
        #expect(sign.page.absoluteString.contains("client_id=maximus%20desktop%2B"))
        #expect(query["redirect_uri"] == "maximus://signed-in")
        #expect(query["nonce"] == "the-device")
        #expect(query["code_challenge_method"] == "S256")
        #expect(query["code_challenge"] == Data(SHA256.hash(data: Data(sign.verifier.utf8))).base64URL)
        #expect(!sign.page.absoluteString.contains(sign.verifier))
        #expect(sign.verifier.count == 64)
        #expect(sign.scheme == "maximus")
        #expect(try start().verifier != sign.verifier)
    }

    @Test func keepsWhatTheProviderHasInItsAddress() throws {
        let sign = try start(invitation(authorize: "https://id.example.com/authorize?tenant=a%26b"))
        #expect(FakePage.query(sign.page)["tenant"] == "a&b")
        #expect(FakePage.query(sign.page)["state"]?.count == 32)
    }

    @Test func takesTheCodeOnlyWithItsOwnState() throws {
        let sign = try start()
        let state = try #require(FakePage.query(sign.page)["state"])
        #expect(try sign.code(from: URL(string: "maximus://signed-in?code=abc&state=\(state)")!) == "abc")
        #expect(try sign.code(from: URL(string: "maximus://signed-in/?code=abc&state=\(state)&iss=x")!) == "abc")
        for back in [
            "maximus://signed-in?code=abc", "maximus://signed-in?code=abc&state=other", "maximus://signed-in?state=\(state)",
            "maximus://signed-in?code=abc&state=\(state)&state=\(state)", "maximus://signed-in?code=a&code=b&state=\(state)",
            "maximus://elsewhere?code=abc&state=\(state)", "other://signed-in?code=abc&state=\(state)",
            "maximus://signed-in/deeper?code=abc&state=\(state)", "maximus://signed-in?code=&state=\(state)",
            "maximus://signed-in?code=a%20b&state=\(state)",
        ] {
            #expect(throws: ServiceProblem.noPage, "\(back)") { try sign.code(from: URL(string: back)!) }
        }
    }

    @Test func tellsANoFromAFailure() throws {
        let sign = try start()
        let state = try #require(FakePage.query(sign.page)["state"])
        #expect(throws: ServiceProblem.cancelled) { try sign.code(from: URL(string: "maximus://signed-in?error=access_denied&state=\(state)")!) }
        #expect(throws: ServiceProblem.signInFailed) { try sign.code(from: URL(string: "maximus://signed-in?error=server_error&state=\(state)")!) }
    }

    @Test func opensNoPageThatIsNotSafe() {
        for bad in [
            invitation(authorize: "http://id.example.com/authorize"), invitation(authorize: "file:///a"), invitation(authorize: "nonsense"),
            invitation(redirect: "https://example.com/back"), invitation(redirect: "http://127.0.0.1/back"), invitation(redirect: "javascript:alert(1)"),
            invitation(redirect: "maximus://signed-in?a=b"), invitation(redirect: ""), invitation(method: "plain"),
        ] {
            #expect(throws: ServiceProblem.noPage, "\(bad)") { try start(bad) }
        }
    }
}
