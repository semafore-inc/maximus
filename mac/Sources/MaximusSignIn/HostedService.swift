import Foundation

/// The address of the sign-in service. The app is shipped with it, and nobody types it.
public struct HostedService: Sendable, Hashable {
    /// Without a slash at the end. Each signature names it, so none works at another service.
    public let address: String
    let isThisComputer: Bool

    /// Nothing for an address that others could listen in on, and for one that is empty: then the app offers no sign-in.
    public init?(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let parts = URLComponents(string: text), let host = parts.host?.lowercased(), !host.isEmpty,
            parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
            parts.path.isEmpty || parts.path == "/", let scheme = parts.scheme?.lowercased(),
            Self.isSafe(scheme: scheme, host: host)
        else { return nil }
        address = "\(scheme)://\(host)" + (parts.port.map { ":\($0)" } ?? "")
        isThisComputer = Self.isThisComputer(host)
    }

    /// From the description of the app. Its signature covers that.
    public static func shipped(with bundle: Bundle = .main) -> HostedService? {
        (bundle.object(forInfoDictionaryKey: "MaximusSignInAddress") as? String).flatMap(HostedService.init)
    }

    func url(_ path: String) -> URL { URL(string: address + path)! }

    /// Whether a page may be opened that this service names. Only a service on this computer may name one without encryption.
    func trusts(page: URL) -> Bool {
        guard let scheme = page.scheme?.lowercased(), let host = page.host(percentEncoded: false)?.lowercased(), !host.isEmpty,
            page.user == nil, page.password == nil
        else { return false }
        return scheme == "https" || isThisComputer && Self.isSafe(scheme: scheme, host: host)
    }

    private static func isSafe(scheme: String, host: String) -> Bool {
        scheme == "https" || scheme == "http" && isThisComputer(host)
    }
    private static func isThisComputer(_ host: String) -> Bool { ["localhost", "127.0.0.1", "::1", "[::1]"].contains(host) }
}
