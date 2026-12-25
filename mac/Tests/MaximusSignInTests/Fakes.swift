import CryptoKit
import Foundation
import MaximusLink
import os

@testable import MaximusSignIn

/// A made-up service: answers what it is told to, and writes down what it was asked.
final class FakeService: Carrying, @unchecked Sendable {
    struct Asked: Sendable {
        let act: String, body: [String: String], credential: String?
        /// The parts of the signature that say what it is for.
        var head: [String: Any] { part(0) }
        var claims: [String: Any] { part(1) }
        private func part(_ index: Int) -> [String: Any] {
            let parts = (credential ?? "").split(separator: ".")
            guard parts.count == 3, let data = Data(base64URL: String(parts[index])) else { return [:] }
            return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        }
    }
    struct Gone: Error {}
    enum Answer: Sendable { case ok(String), no(Int, String), raw(Int, String), nothing }

    var retryAfter: Double?
    private let lock = NSLock()
    private var answers: [String: [Answer]] = [:]
    private var log: [Asked] = []
    private var gates: [String: Gate] = [:]
    var asked: [Asked] { lock.withLock { log } }
    func count(_ act: String) -> Int { asked.count { $0.act == act } }

    /// The last answer is given again and again.
    func answer(_ act: String, _ answer: Answer...) { lock.withLock { answers[act] = answer } }

    /// The answer comes only when the gate opens.
    func hold(_ act: String) -> Gate {
        let gate = Gate()
        lock.withLock { gates[act] = gate }
        return gate
    }

    func carry(_ request: URLRequest) async throws -> Carried {
        let act = "\(request.httpMethod ?? "") \(request.url?.path() ?? "")"
        let body = request.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let credential = request.value(forHTTPHeaderField: "Authorization").map { String($0.dropFirst("Bearer ".count)) }
        let answer: Answer = lock.withLock {
            log.append(Asked(act: act, body: body.compactMapValues { $0 as? String }, credential: credential))
            let left = answers[act] ?? []
            if left.count > 1 { answers[act] = Array(left.dropFirst()) }
            return left.first ?? .raw(404, "nothing here")
        }
        if let gate = lock.withLock({ gates.removeValue(forKey: act) }) { await gate.pass() }
        switch answer {
        case .ok(let data): return Carried(status: 200, body: Data(#"{"ok":true,"data":\#(data),"error":null}"#.utf8))
        case .no(let status, let code): return Carried(status: status, body: Data(#"{"ok":false,"data":null,"error":"\#(code)"}"#.utf8))
        case .raw(let status, let text): return Carried(status: status, body: Data(text.utf8), retryAfter: retryAfter)
        case .nothing: throw Gone()
        }
    }

    static let invitation =
        #"{"authorize":"https://id.example.com/authorize","client_id":"maximus-desktop","redirect_uri":"maximus://signed-in","scope":"openid email","code_challenge_method":"S256"}"#
    static func grant(_ grant: String = "sg_secret-grant", session: String? = nil) -> Answer {
        .ok(#"{"url":"wss://gateway.example.com/agent","grant":"\#(grant)","expires_at":"soon","max_duration_s":3600,"session":\#(session.map { "\"\($0)\"" } ?? "null")}"#)
    }

    static func working() -> FakeService {
        let service = FakeService()
        service.answer("GET /v1/sign-in", .ok(invitation))
        service.answer("POST /v1/devices", .ok(#"{"device":"x","expires_at":2000000000}"#))
        service.answer("POST /v1/connect", grant())
        service.answer("POST /v1/sessions", .ok("{}"))
        service.answer("DELETE /v1/me", .ok("{}"))
        return service
    }
}

/// Holds one answer back until the test lets it go.
final class Gate: Sendable {
    private let (stream, end) = AsyncStream<Void>.makeStream()
    func open() { end.finish() }
    /// In a task of its own, so that a cancelled request gets its late answer all the same.
    func pass() async { await Task { [stream] in for await _ in stream {} }.value }
}

/// Time that passes only where somebody waits for it.
final class FakeTime: Sendable {
    private let state = OSAllocatedUnfairLock(initialState: (now: ContinuousClock.now, slept: [Duration]()))
    var slept: [Duration] { state.withLock { $0.slept } }
    func pass(_ time: Duration) { state.withLock { $0.now += time } }
    var waiting: HostedEntry.Waiting {
        HostedEntry.Waiting(
            now: { self.state.withLock { $0.now } },
            sleep: { time in
                try Task.checkCancellation()
                self.state.withLock {
                    $0.now += time
                    $0.slept.append(time)
                }
            }, spread: { 1 })
    }
}

/// The person in front of the sign-in window.
@MainActor final class FakePage: SignInPage {
    private(set) var opened: [URL] = []
    private(set) var closes = 0
    var isStuck = false
    /// Like a window that has its answer already when somebody closes it.
    var isTooLateToClose = false
    private var waiting: CheckedContinuation<URL, any Error>?
    /// Where the window leads. Gets the state of the request.
    var answer: (String) throws -> URL = { URL(string: "maximus://signed-in?code=the-code&state=\($0)")! }

    func open(_ page: URL, backTo scheme: String) async throws -> URL {
        opened.append(page)
        if isStuck { return try await withCheckedThrowingContinuation { waiting = $0 } }
        return try answer(Self.query(page)["state"] ?? "")
    }
    func close() {
        closes += 1
        guard !isTooLateToClose else { return }
        waiting?.resume(throwing: ServiceProblem.cancelled)
        waiting = nil
    }
    func finish() throws {
        try waiting?.resume(returning: answer(Self.query(opened[opened.count - 1])["state"] ?? ""))
        waiting = nil
    }
    nonisolated static func query(_ page: URL) -> [String: String] {
        let items = URLComponents(url: page, resolvingAgainstBaseURL: false)?.queryItems ?? []
        return Dictionary(items.map { ($0.name, $0.value ?? "") }) { $1 }
    }
}

extension Data {
    init?(base64URL text: String) {
        let plain = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        self.init(base64Encoded: plain + String(repeating: "=", count: (4 - plain.count % 4) % 4))
    }
}

let hosted = HostedService("https://sign-in.example.com")!
