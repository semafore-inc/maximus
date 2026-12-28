import Foundation
import Network

/// One question to a program of ours, on a connection of its own. That is looked at before the key and the sound go there.
@MainActor final class Question {
    private let connection: NWConnection
    private let request: Data
    private let isOurs: (UInt16) async -> Bool
    private var answer = HTTPAnswer()
    private var look: Task<Void, Never>?
    private var reply: CheckedContinuation<Result<(status: Int, body: Data), Again.Failure>, Never>?

    /// - Parameter isOurs: gets our own port of the connection. Before it says yes, nothing goes out.
    init(_ door: Helper.Door, path: String, kind: String, body: Data, isOurs: @escaping (UInt16) async -> Bool) {
        let how = NWParameters.tcp
        how.preferNoProxies = true  // one that is set for something else must not get the sound or the key
        connection = NWConnection(host: "127.0.0.1", port: .init(rawValue: door.port)!, using: how)
        let head = [
            "POST \(path) HTTP/1.1", "Host: 127.0.0.1:\(door.port)", "Authorization: Bearer \(door.key)", "Content-Type: \(kind)",
            "Content-Length: \(body.count)", "Connection: close",
        ]
        request = Data((head.joined(separator: "\r\n") + "\r\n\r\n").utf8) + body
        self.isOurs = isOurs
    }

    /// Whoever asks decides how long to wait, and cancels its task then.
    func ask() async throws(Again.Failure) -> (status: Int, body: Data) {
        let result = await withTaskCancellationHandler {
            await withCheckedContinuation { over in
                reply = over
                guard !Task.isCancelled else { return end(.failure(.unreachable)) }
                connection.stateUpdateHandler = { [weak self] state in MainActor.assumeIsolated { self?.changed(state) } }
                connection.start(queue: .main)
            }
        } onCancel: {
            Task { @MainActor in self.end(.failure(.unreachable)) }
        }
        return try result.get()
    }

    private func changed(_ state: NWConnection.State) {
        guard reply != nil else { return }
        switch state {
        case .ready:
            guard case .hostPort(_, let port)? = connection.currentPath?.localEndpoint else { return end(.failure(.unreachable)) }
            look = Task { [weak self, isOurs] in
                let isOurs = await isOurs(port.rawValue)
                if !Task.isCancelled { self?.send(ifIsOurs: isOurs) }
            }
        case .waiting, .failed, .cancelled: end(.failure(.unreachable))
        default: break
        }
    }

    private func send(ifIsOurs isOurs: Bool) {
        guard reply != nil else { return }
        guard isOurs else { return end(.failure(.notOurs)) }
        // If that fails, `receive` says so. It may also have answered before it took all, as with a wrong key.
        connection.send(content: request, completion: .idempotent)
        receive()
    }

    private func receive() {
        connection.receive(minimumIncompleteLength: 1, maximumLength: HTTPAnswer.largest) { [weak self] data, _, isOver, error in
            MainActor.assumeIsolated { self?.take(data, isOver: isOver || error != nil) }
        }
    }

    private func take(_ data: Data?, isOver: Bool) {
        guard reply != nil else { return }
        guard answer.take(data ?? Data()) else { return end(.failure(.tooMuch)) }
        if let whole = answer.whole(isOver: isOver) { return end(.success(whole)) }
        if isOver { end(.failure(.unreachable)) } else { receive() }
    }

    private func end(_ result: Result<(status: Int, body: Data), Again.Failure>) {
        guard let reply else { return }
        self.reply = nil
        look?.cancel()
        connection.stateUpdateHandler = nil
        connection.cancel()
        reply.resume(returning: result)
    }
}
