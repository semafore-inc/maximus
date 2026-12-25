import CryptoKit
import Foundation

/// Opens the page of the identity provider in a window of the system, and gives the address that it leads back to.
@MainActor public protocol SignInPage: AnyObject {
    func open(_ page: URL, backTo scheme: String) async throws -> URL
    func close()
}

/// One sign-in with OpenID Connect and PKCE. What it makes up is used once and never saved.
struct BrowserSignIn: Sendable {
    let page: URL
    let scheme: String
    let verifier = Data.random(48).base64URL
    private let state = Data.random(24).base64URL
    private let redirect: URLComponents

    /// - Parameter device: goes along as the nonce, so that a code which somebody else gets hold of signs in no other device.
    init(_ invitation: Invitation, at service: HostedService, for device: String) throws {
        guard invitation.method == "S256", let redirect = URLComponents(string: invitation.redirect), let scheme = redirect.scheme,
            // Such an address comes back to this window only. A web address would go to whoever has the site.
            Self.isOwn(scheme), redirect.query == nil, redirect.fragment == nil,
            var parts = URLComponents(string: invitation.authorize), parts.fragment == nil, let plain = parts.url, service.trusts(page: plain)
        else { throw ServiceProblem.noPage }
        let challenge = Data(SHA256.hash(data: Data(verifier.utf8))).base64URL
        let ours = [
            ("response_type", "code"), ("client_id", invitation.clientID), ("redirect_uri", invitation.redirect),
            ("scope", invitation.scope), ("state", state), ("nonce", device), ("code_challenge", challenge),
            ("code_challenge_method", "S256"),
            // Somebody who has signed out may want to use another account.
            ("prompt", "select_account"),
        ]
        // `queryItems` leaves a plus as it is, which a server reads as a space.
        let query = ours.map { "\($0)=\(Self.quoted($1))" }.joined(separator: "&")
        parts.percentEncodedQuery = [parts.percentEncodedQuery, query].compactMap(\.self).filter { !$0.isEmpty }.joined(separator: "&")
        guard let page = parts.url else { throw ServiceProblem.noPage }
        (self.page, self.scheme, self.redirect) = (page, scheme, redirect)
    }

    /// The code from the address that the window came back with.
    func code(from back: URL) throws -> String {
        guard let parts = URLComponents(url: back, resolvingAgainstBaseURL: false),
            parts.scheme?.lowercased() == redirect.scheme?.lowercased(), parts.host?.lowercased() == redirect.host?.lowercased(),
            parts.port == redirect.port, parts.path == redirect.path || parts.path == "/" && redirect.path.isEmpty,
            only("state", in: parts) == state
        else { throw ServiceProblem.noPage }
        if let error = only("error", in: parts) { throw error == "access_denied" ? ServiceProblem.cancelled : .signInFailed }
        guard let code = only("code", in: parts), (1...2048).contains(code.utf8.count), code.utf8.allSatisfy({ (0x21...0x7E).contains($0) })
        else { throw ServiceProblem.noPage }
        return code
    }

    /// Nothing if it is there twice.
    private func only(_ name: String, in parts: URLComponents) -> String? {
        let found = (parts.queryItems ?? []).filter { $0.name == name }
        return found.count == 1 ? found[0].value : nil
    }

    private static func isOwn(_ scheme: String) -> Bool {
        !["http", "https", "file", "ftp", "data", "about", "blob", "javascript", "ws", "wss"].contains(scheme.lowercased())
    }

    private static func quoted(_ text: String) -> String {
        text.addingPercentEncoding(withAllowedCharacters: CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~")) ?? ""
    }
}
