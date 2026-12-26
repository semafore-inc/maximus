import Foundation
import Network

@testable import MaximusSemafore

/// Passes bytes on to a port on this computer, until it is told to cut every connection. It can also play a hostile server
/// and add messages of its own, as fast as the app takes them.
final class Relay: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "relay")
    private var open: [NWConnection] = []
    private var flood: (() -> String)?
    private var isPaced = false
    private var added = 0
    private var passed = 0
    private var free = DispatchTime.now()
    /// How many bytes the app has sent, with everything that the connection adds.
    var bytesFromApp: Int { queue.sync { passed } }
    /// How many messages were added.
    var count: Int { queue.sync { added } }
    let port: Int
    /// Seconds for each byte that the app sends, as on a slower network.
    private let pace: Double
    private let delay: Double

    /// - Parameters:
    ///   - megabits: how much the app can send in a second. Without it, as much as this computer can.
    ///   - delay: for how many seconds a caller is held before anything goes on to the port, as while a server starts.
    init(to target: Int, megabits: Double? = nil, after delay: Double = 0) async throws {
        self.delay = delay
        pace = megabits.map { 8 / ($0 * 1_000_000) } ?? 0
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let listener = try NWListener(using: parameters)
        self.listener = listener
        let found = AsyncStream<Int>.makeStream()
        listener.stateUpdateHandler = { if case .ready = $0 { found.continuation.yield(Int(listener.port?.rawValue ?? 0)) } }
        let incoming = AsyncStream<NWConnection>.makeStream()
        listener.newConnectionHandler = { incoming.continuation.yield($0) }
        listener.start(queue: queue)
        var ports = found.stream.makeAsyncIterator()
        port = await ports.next() ?? 0
        Task { [weak self] in
            for await one in incoming.stream { self?.join(one, target) }
        }
    }

    func cut() {
        queue.sync {
            open.forEach { $0.forceCancel() }
            open = []
        }
    }

    /// Goes on with every new connection, too. If it is paced, it sends just as much as the app allows, so that the
    /// connection lasts.
    func flood(paced: Bool, _ message: @escaping () -> String) { queue.sync { (flood, isPaced) = (message, paced) } }

    private func join(_ one: NWConnection, _ target: Int) {
        let other = NWConnection(host: "127.0.0.1", port: .init(rawValue: UInt16(target))!, using: .tcp)
        queue.sync { open += [one, other] }
        one.start(queue: queue)
        queue.asyncAfter(deadline: .now() + delay) { [self] in
            other.start(queue: queue)
            carry(from: one, to: other)
            carry(from: other, to: one, as: Frames())
        }
    }

    /// From the server. Only whole messages go on, so that others can stand between them.
    private func carry(from server: NWConnection, to app: NWConnection, as frames: Frames) {
        server.receive(minimumIncompleteLength: 1, maximumLength: 65_536) { [weak self] data, _, isOver, error in
            if let data { app.send(content: frames.whole(adding: data), completion: .contentProcessed { _ in }) }
            guard !isOver, error == nil else { return app.cancel() }
            // Not before the server has said welcome.
            if frames.count > 0, !frames.isFlooding { self?.add(to: app, frames) }
            self?.carry(from: server, to: app, as: frames)
        }
    }

    private func add(to app: NWConnection, _ frames: Frames) {
        frames.isFlooding = true
        guard let text = flood?() else {
            queue.asyncAfter(deadline: .now() + .milliseconds(5)) { [weak self] in
                if app.state == .ready { self?.add(to: app, frames) }
            }
            return
        }
        added += 1
        let pause = isPaced ? max(1 / Allowance.messages, Double(text.utf8.count) / Allowance.bytes) : 0
        app.send(content: Frames.frame(text), completion: .contentProcessed { [weak self] error in
            guard error == nil else { return }
            self?.queue.asyncAfter(deadline: .now() + pause) { [weak self] in self?.add(to: app, frames) }
        })
    }

    private func carry(from one: NWConnection, to other: NWConnection) {
        one.receive(minimumIncompleteLength: 1, maximumLength: pace > 0 ? 4096 : 65_536) { [weak self] data, _, isOver, error in
            // On the queue already.
            self?.passed += data?.count ?? 0
            if let data { other.send(content: data, completion: .contentProcessed { _ in }) }
            guard !isOver, error == nil else { return other.cancel() }
            guard let self, pace > 0 else { self?.carry(from: one, to: other); return }
            // Counted from when the last piece was due, so that late timers do not add up.
            free = max(free, .now() - 0.05) + pace * Double(data?.count ?? 0)
            queue.asyncAfter(deadline: free, flags: .enforceQoS) { [weak self] in self?.carry(from: one, to: other) }
        }
    }
}

/// Finds where the messages of a WebSocket end, on the way from a server.
private final class Frames: @unchecked Sendable {
    private var rest = Data()
    private var isOpen = false
    private(set) var count = 0
    var isFlooding = false

    func whole(adding data: Data) -> Data {
        rest += data
        var out = Data()
        while let length = next() {
            out += rest.prefix(length)
            rest = Data(rest.dropFirst(length))
        }
        return out
    }

    /// The length of the first whole part: the answer to the handshake, and then one message after the other.
    private func next() -> Int? {
        guard isOpen else {
            guard let end = rest.range(of: Data("\r\n\r\n".utf8)) else { return nil }
            isOpen = true
            return end.upperBound
        }
        guard rest.count >= 2 else { return nil }
        let short = Int(rest[1] & 0x7F), more = short == 126 ? 2 : short == 127 ? 8 : 0
        guard rest.count >= 2 + more else { return nil }
        let length = more == 0 ? short : rest[2..<(2 + more)].reduce(0) { $0 << 8 | Int($1) }
        guard rest.count >= 2 + more + length else { return nil }
        count += 1
        return 2 + more + length
    }

    static func frame(_ text: String) -> Data {
        let body = Data(text.utf8)
        var head = Data([0x81])
        switch body.count {
        case ..<126: head.append(UInt8(body.count))
        case ..<65_536: head += [126, UInt8(body.count >> 8), UInt8(body.count & 0xFF)]
        default: head += [127] + (0..<8).map { UInt8(truncatingIfNeeded: body.count >> (56 - 8 * $0)) }
        }
        return head + body
    }
}
