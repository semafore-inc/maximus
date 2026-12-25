import Foundation
import MaximusKit
import Testing

@testable import MaximusSignIn

/// The real sign-in service in a process of its own, with a made-up identity provider. Both only on this Mac.
final class LocalService: @unchecked Sendable {
    /// The folder `server/deploy` of a checkout that has the service, and a Python with what it needs.
    static let source = ProcessInfo.processInfo.environment["MAXIMUS_SIGNIN_SOURCE"].flatMap { $0.isEmpty ? nil : $0 }
    static let python = ProcessInfo.processInfo.environment["MAXIMUS_SERVER_PYTHON"].flatMap { $0.isEmpty ? nil : $0 }
    static var isThere: Bool { source != nil && python != nil }
    static let missing: Comment = "NOT TESTED against the service: set MAXIMUS_SIGNIN_SOURCE and MAXIMUS_SERVER_PYTHON"
    struct TooLate: Error {}

    private let process = Process()
    private let input = Pipe(), output = Pipe()
    private let lock = NSLock()
    private var rest = Data(), told: [JSONValue] = []
    private var orders = 0
    private var lines: [JSONValue] { lock.withLock { told } }
    var ended: [String] { lines.compactMap { $0["ended"]?.string } }
    var service: HostedService { HostedService(lines.first?["address"]?.string ?? "")! }

    init(_ options: [String: JSONValue] = [:]) async throws {
        let source = URL(filePath: try #require(Self.source))
        process.executableURL = URL(filePath: try #require(Self.python))
        process.arguments = [URL(filePath: #filePath).deletingLastPathComponent().appending(path: "Service/serve.py").path, JSONValue.object(options).text]
        let code = [source.appending(path: "src"), source, source.deletingLastPathComponent().appending(path: "src")].map(\.path)
        process.environment = ProcessInfo.processInfo.environment.merging(
            ["PYTHONPATH": code.joined(separator: ":"), "PYTHONDONTWRITEBYTECODE": "1"]) { $1 }
        process.standardInput = input
        process.standardOutput = output
        output.fileHandleForReading.readabilityHandler = { [weak self] in self?.take($0.availableData) }
        try process.run()
        try await until(60) { self.lines.first?["address"] != nil }
    }

    deinit {
        output.fileHandleForReading.readabilityHandler = nil
        // It ends by itself then, and takes the server along that it started.
        try? input.fileHandleForWriting.close()
        process.waitUntilExit()
    }

    /// Has it done before it comes back.
    func order(_ what: [String: JSONValue]) async throws {
        orders += 1
        let number = orders
        let line = JSONValue.object(what.merging(["number": .number(Double(number))]) { $1 }).text + "\n"
        try input.fileHandleForWriting.write(contentsOf: Data(line.utf8))
        try await until(20) { self.lines.contains { $0["done"]?.int == number } }
    }

    private func take(_ data: Data) {
        lock.withLock {
            rest += data
            while let end = rest.firstIndex(of: 10) {
                if let line = try? JSONValue(parsing: String(decoding: rest[rest.startIndex..<end], as: UTF8.self)) { told.append(line) }
                rest = Data(rest[(end + 1)...])
            }
        }
    }
}

func until(_ seconds: Double, isolation: isolated (any Actor)? = #isolation, _ isTrue: () -> Bool) async throws {
    let end = ContinuousClock.now + .seconds(seconds)
    while !isTrue() {
        guard ContinuousClock.now < end else { throw LocalService.TooLate() }
        try await Task.sleep(for: .milliseconds(5))
    }
}

/// Stands in for the sign-in window: asks the made-up provider as this person, and follows it back. Shows nothing.
@MainActor final class QuietPage: NSObject, SignInPage, URLSessionTaskDelegate {
    var email: String
    init(_ email: String) { self.email = email }

    func open(_ page: URL, backTo scheme: String) async throws -> URL {
        #expect(page.host() == "127.0.0.1")
        let asked = page.appending(queryItems: [URLQueryItem(name: "login_hint", value: email)])
        let (_, answer) = try await URLSession(configuration: .ephemeral).data(for: URLRequest(url: asked), delegate: self)
        let back = (answer as? HTTPURLResponse)?.value(forHTTPHeaderField: "Location")
        return try #require(back.flatMap(URL.init(string:)))
    }
    func close() {}

    nonisolated func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest
    ) async -> URLRequest? { nil }
}
