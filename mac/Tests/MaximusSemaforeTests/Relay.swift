import Foundation
import Network

/// Passes bytes on to a port on this computer, until it is told to cut every connection.
final class Relay: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "relay")
    private var open: [NWConnection] = []
    let port: Int

    init(to target: Int) async throws {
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

    private func join(_ one: NWConnection, _ target: Int) {
        let other = NWConnection(host: "127.0.0.1", port: .init(rawValue: UInt16(target))!, using: .tcp)
        queue.sync { open += [one, other] }
        one.start(queue: queue)
        other.start(queue: queue)
        carry(from: one, to: other)
        carry(from: other, to: one)
    }

    private func carry(from one: NWConnection, to other: NWConnection) {
        one.receive(minimumIncompleteLength: 1, maximumLength: 65_536) { [weak self] data, _, isOver, error in
            if let data { other.send(content: data, completion: .contentProcessed { _ in }) }
            guard !isOver, error == nil else { return other.cancel() }
            self?.carry(from: one, to: other)
        }
    }
}
