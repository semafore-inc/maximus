import Foundation
import Network
import Testing

/// Something on this Mac that answers like a platform in front of a server that does not run yet. It speaks only enough HTTP to
/// turn a caller away.
final class Gateway: @unchecked Sendable {
    struct Answer: Sendable, CustomTestStringConvertible {
        /// Seconds until it says something.
        var after = 0.0
        /// Without one, it only hangs up.
        var status: Int?
        var headers: [String: String] = [:]
        /// It takes the call and never says anything.
        var isSilent = false
        var testDescription: String { isSilent ? "silent" : "\(status ?? 0) after \(after) s" }
    }

    private let listener: NWListener
    private let queue = DispatchQueue(label: "gateway")
    private let answer: Answer
    private var lines: [ObjectIdentifier: NWConnection] = [:]
    private var count = 0
    /// How often somebody called.
    var calls: Int { queue.sync { count } }
    /// How many callers have not hung up.
    var open: Int { queue.sync { lines.count } }
    let port: Int

    init(_ answer: Answer) async throws {
        self.answer = answer
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let listener = try NWListener(using: parameters)
        self.listener = listener
        let found = AsyncStream<Int>.makeStream(), incoming = AsyncStream<NWConnection>.makeStream()
        listener.stateUpdateHandler = { if case .ready = $0 { found.continuation.yield(Int(listener.port?.rawValue ?? 0)) } }
        listener.newConnectionHandler = { incoming.continuation.yield($0) }
        listener.start(queue: queue)
        var ports = found.stream.makeAsyncIterator()
        port = await ports.next() ?? 0
        Task { [weak self] in
            for await line in incoming.stream { self?.take(line) }
        }
    }
    deinit { listener.cancel() }

    private func take(_ line: NWConnection) {
        queue.sync {
            count += 1
            lines[ObjectIdentifier(line)] = line
        }
        line.start(queue: queue)
        listen(to: line, isFirst: true)
    }

    private func listen(to line: NWConnection, isFirst: Bool) {
        line.receive(minimumIncompleteLength: 1, maximumLength: 65_536) { [weak self] _, _, isOver, error in
            guard let self else { return line.cancel() }
            guard !isOver, error == nil else { return hangUp(line) }
            if isFirst, !answer.isSilent { queue.asyncAfter(deadline: .now() + answer.after) { self.say(line) } }
            listen(to: line, isFirst: false)
        }
    }

    private func say(_ line: NWConnection) {
        guard let status = answer.status else { return hangUp(line) }
        let fields = answer.headers.map { "\($0): \($1)\r\n" }.joined()
        let text = "HTTP/1.1 \(status) No\r\n\(fields)Content-Length: 2\r\nConnection: close\r\n\r\n{}"
        line.send(content: Data(text.utf8), completion: .contentProcessed { [weak self] _ in self?.hangUp(line) })
    }

    private func hangUp(_ line: NWConnection) {
        line.cancel()
        lines[ObjectIdentifier(line)] = nil
    }
}
