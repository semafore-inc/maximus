import Foundation
import MaximusLink

/// Carries one request. Tests put their own in here.
public protocol Carrying: Sendable {
    func carry(_ request: URLRequest) async throws -> (status: Int, body: Data)
}

/// Keeps nothing: no cookies, no cache, nothing on the disk.
public final class WebCarrier: NSObject, Carrying, URLSessionTaskDelegate, Sendable {
    /// The largest answer is a list of a few devices.
    static let mostBytes = 64 * 1024
    private struct TooLong: Error {}

    private let session: URLSession = {
        let settings = URLSessionConfiguration.ephemeral
        settings.urlCache = nil
        settings.httpCookieStorage = nil
        settings.httpShouldSetCookies = false
        settings.urlCredentialStorage = nil
        settings.requestCachePolicy = .reloadIgnoringLocalCacheData
        settings.timeoutIntervalForRequest = 15
        settings.timeoutIntervalForResource = 20
        settings.waitsForConnectivity = false
        settings.tlsMinimumSupportedProtocolVersion = .TLSv12
        return URLSession(configuration: settings)
    }()

    public func carry(_ request: URLRequest) async throws -> (status: Int, body: Data) {
        let (bytes, answer) = try await session.bytes(for: request, delegate: self)
        var body = Data()
        for try await byte in bytes {
            guard body.count < Self.mostBytes else {
                bytes.task.cancel()
                throw TooLong()
            }
            body.append(byte)
        }
        return ((answer as? HTTPURLResponse)?.statusCode ?? 0, body)
    }

    /// A signature goes to nobody but the service.
    public func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest
    ) async -> URLRequest? { nil }
}

/// What the service tells about signing in.
struct Invitation: Decodable, Sendable, Equatable {
    let authorize: String, clientID: String, redirect: String, scope: String, method: String
    enum CodingKeys: String, CodingKey {
        case authorize, scope
        case clientID = "client_id", redirect = "redirect_uri", method = "code_challenge_method"
    }
}

/// The way into one session.
struct Connect: Decodable, Sendable {
    let url: String
    /// Never shows itself, like any other token.
    let grant: ServerToken
    /// Only the first session with this grant has it, if the service knows it already.
    let session: String?
    enum CodingKeys: CodingKey { case url, grant, session }
    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        url = try values.decode(String.self, forKey: .url)
        grant = try ServerToken(values.decode(String.self, forKey: .grant))
        session = try values.decodeIfPresent(String.self, forKey: .session)
    }
}

/// A Mac that is signed in to the same account.
public struct SignedInDevice: Decodable, Sendable, Equatable, Identifiable {
    public let id: String
    public let isThis: Bool
    public let since: Date
    public let used: Date
    enum CodingKeys: String, CodingKey { case id = "device", isThis = "this", since, used }
    public init(id: String, isThis: Bool, since: Date, used: Date) {
        (self.id, self.isThis, self.since, self.used) = (id, isThis, since, used)
    }
}

/// Speaks with the service. Each function asks once and never again by itself.
struct ServiceClient: Sendable {
    let service: HostedService
    let carrier: any Carrying
    var now: @Sendable () -> Date = { .now }

    private struct Envelope<Value: Decodable>: Decodable { let ok: Bool, data: Value?, error: String? }
    private struct Nothing: Decodable {}
    private struct Devices: Decodable { let devices: [SignedInDevice] }

    /// Anybody may ask this, so it is the only request without a signature.
    func invitation() async throws -> Invitation { try await ask("GET", "/v1/sign-in", key: nil) }

    func signIn(code: String, verifier: String, key: any DeviceKey) async throws {
        let body: [String: Any] = ["code": code, "verifier": verifier, "key": key.jwk]
        let _: Nothing = try await ask("POST", "/v1/devices", key: key, body: body)
    }

    func connect(_ key: any DeviceKey) async throws -> Connect { try await ask("POST", "/v1/connect", key: key) }

    func claim(session: String, _ key: any DeviceKey) async throws {
        let _: Nothing = try await ask("POST", "/v1/sessions", key: key, body: ["session": session])
    }

    func devices(_ key: any DeviceKey) async throws -> [SignedInDevice] {
        let found: Devices = try await ask("GET", "/v1/devices", key: key)
        return found.devices
    }

    func remove(device: String, _ key: any DeviceKey) async throws {
        // It becomes a part of the address.
        guard device.count == 43, device.utf8.allSatisfy(Self.isNameByte) else { throw ServiceProblem.mistake("bad_device") }
        let _: Nothing = try await ask("DELETE", "/v1/devices/\(device)", key: key)
    }

    func deleteEverything(_ key: any DeviceKey) async throws { let _: Nothing = try await ask("DELETE", "/v1/me", key: key) }

    static func isNameByte(_ byte: UInt8) -> Bool {
        (0x30...0x39).contains(byte) || (0x41...0x5A).contains(byte) || (0x61...0x7A).contains(byte) || byte == 0x2D || byte == 0x5F
    }

    private func ask<Value: Decodable>(_ method: String, _ path: String, key: (any DeviceKey)?, body: [String: Any]? = nil) async throws -> Value {
        var request = URLRequest(url: service.url(path))
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let key {
            // The time inside starts to run now.
            guard let proof = try? Proof.make(for: "\(method) \(path)", at: service, with: key, now: now()) else { throw ServiceProblem.noKey }
            request.setValue("Bearer \(proof)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let status: Int, data: Data
        do { (status, data) = try await carrier.carry(request) } catch {
            try Task.checkCancellation()
            throw ServiceProblem.noAnswer
        }
        return try Self.read(data, status: status)
    }

    /// Something between here and the service may answer in its place, with a page in place of data.
    static func read<Value: Decodable>(_ data: Data, status: Int) throws -> Value {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .secondsSince1970
        // The code first, because a refusal has no data to read.
        guard let kind = try? decoder.decode(Envelope<Nothing>.self, from: data) else { throw ServiceProblem.tryAgain }
        guard kind.ok, (200..<300).contains(status) else { throw ServiceProblem(code: kind.error ?? "", status: status) }
        guard let value = try? decoder.decode(Envelope<Value>.self, from: data).data else { throw ServiceProblem.mistake("unknown_answer") }
        return value
    }
}
