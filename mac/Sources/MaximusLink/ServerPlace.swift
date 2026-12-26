import Foundation
import MaximusKit

/// Where the server is, from what the person typed. It can only be made for an address that nobody can listen in on:
/// one with encryption, or one on this computer.
public struct ServerPlace: Sendable, Hashable {
    public enum Problem: Error, Sendable, Equatable, CaseIterable {
        case empty, unreadable, notEncrypted, hasMore

        public var words: String {
            switch self {
            case .empty: "Enter the address of your server."
            case .unreadable: "This is not an address. It looks like maximus.example.com."
            case .notEncrypted:
                "Without encryption, others on the network could see your screen and read the token. Use an address that starts with wss://. Only an address on this Mac works without it."
            case .hasMore: "Enter the address only, without a name, a password or a token in it."
            }
        }
    }

    /// The port and the path that the server uses by itself.
    static let port = 8765, path = "/agent"

    public let url: URL
    public let isThisComputer: Bool
    /// The host and the port. A token belongs to one of these and never goes to another.
    public let host: String

    /// The server on this Mac, as it starts without any settings.
    public static let thisMac = ServerPlace(
        url: URL(string: "ws://127.0.0.1:\(port)\(path)")!, isThisComputer: true, host: "127.0.0.1:\(port)")

    private init(url: URL, isThisComputer: Bool, host: String) {
        (self.url, self.isThisComputer, self.host) = (url, isThisComputer, host)
    }

    public init(_ typed: String) throws(Problem) {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { throw .empty }
        let hasScheme = text.contains("://")
        guard var parts = URLComponents(string: hasScheme ? text : "any://" + text),
            let name = parts.host?.lowercased(), !name.isEmpty, name.utf8.allSatisfy(Self.isHostByte),
            parts.port.map({ (1...65_535).contains($0) }) ?? true
        else { throw .unreadable }
        guard parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil else { throw .hasMore }
        let isHere = Self.isThisComputer(name)
        switch parts.scheme?.lowercased() {
        case "wss", "https": parts.scheme = "wss"
        case "ws", "http": parts.scheme = "ws"
        case "any" where !hasScheme: parts.scheme = isHere ? "ws" : "wss"
        default: throw .unreadable
        }
        guard parts.scheme == "wss" || isHere else { throw .notEncrypted }
        parts.host = name
        if parts.scheme == "ws", parts.port == nil { parts.port = Self.port }
        if parts.path.isEmpty || parts.path == "/" { parts.path = Self.path }
        guard let url = parts.url else { throw .unreadable }
        self.init(url: url, isThisComputer: isHere, host: "\(name):\(parts.port ?? 443)")
    }

    /// How the bar and Settings call it.
    public var words: String {
        isThisComputer ? Destination.thisMac.name : host.hasSuffix(":443") ? String(host.dropLast(4)) : host
    }

    /// Only names and numbers that can never mean another computer.
    private static func isThisComputer(_ host: String) -> Bool {
        if host == "localhost" || host == "[::1]" || host == "::1" { return true }
        let parts = host.split(separator: ".", omittingEmptySubsequences: false)
        return parts.count == 4 && parts[0] == "127" && parts.allSatisfy { UInt8($0) != nil }
    }

    private static func isHostByte(_ byte: UInt8) -> Bool {
        switch byte {
        case UInt8(ascii: "a")...UInt8(ascii: "z"), UInt8(ascii: "0")...UInt8(ascii: "9"): true
        default: "-.:[]".utf8.contains(byte)
        }
    }
}
