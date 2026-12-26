import Foundation
import MaximusKit

/// One sentence on a connection of its own, so that none can get the words of another.
@MainActor final class Sentence {
    /// Sound that the program has not taken yet, 10 s. It is stuck then.
    private static let most = 320_000

    private let socket: URLSessionWebSocketTask
    private let queue: AsyncStream<URLSessionWebSocketTask.Message>.Continuation
    private let onWords: (HeardWords) -> Void
    private var tasks: [Task<Void, Never>] = []
    private var written = Written()
    private var waiting = 0
    private var hasSound = false
    private var isOver = false
    private var reply: ((HeardWords) -> Void)?

    init(_ door: Helper.Door, web: URLSession, onWords: @escaping (HeardWords) -> Void) {
        var request = URLRequest(url: door.url("ws", "/v1/audio/transcriptions/realtime"))
        request.setValue("Bearer \(door.key)", forHTTPHeaderField: "Authorization")
        socket = web.webSocketTask(with: request)
        self.onWords = onWords
        let (messages, queue) = AsyncStream.makeStream(of: URLSessionWebSocketTask.Message.self)
        self.queue = queue
        queue.yield(.string(#"{"type":"session.update","session":{"sample_rate":16000,"language":"auto","automatic_punctuation":true}}"#))
        socket.resume()
        let socket = socket
        tasks = [
            Task { [weak self] in
                do {
                    for await message in messages {
                        try await socket.send(message)
                        if case .data(let sound) = message { self?.waiting -= sound.count }
                    }
                } catch { self?.fail() }
            },
            Task { [weak self] in
                while let message = try? await socket.receive(), let self, self.read(message) {}
                self?.fail()
            },
        ]
    }

    func hear(_ samples: [Float]) {
        guard !isOver, reply == nil, !samples.isEmpty else { return }
        let sound = samples.map { Int16(max(-1, min(1, $0.isFinite ? $0 : 0)) * 32_767).littleEndian }.withUnsafeBytes { Data($0) }
        waiting += sound.count
        guard waiting <= Self.most else { return fail() }
        hasSound = true
        queue.yield(.data(sound))
    }

    func finish(_ reply: @escaping (HeardWords) -> Void) {
        guard !isOver else { return reply(cut) }
        guard hasSound else {
            end()
            return reply(HeardWords(""))
        }
        self.reply = reply
        queue.yield(.string(#"{"type":"input_audio_buffer.commit"}"#))
        queue.finish()
        // Whoever asked gives up earlier. This only lets go of a program that is stuck.
        tasks.append(
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(4))
                if !Task.isCancelled { self?.fail() }
            })
    }

    /// Nobody wants the rest.
    func end() {
        (isOver, reply) = (true, nil)
        queue.finish()
        tasks.forEach { $0.cancel() }
        socket.cancel(with: .normalClosure, reason: nil)
    }

    private var cut: HeardWords { HeardWords(written.heard.text, words: written.heard.words, isCut: true) }

    /// Whether there is more to come.
    private func read(_ message: URLSessionWebSocketTask.Message) -> Bool {
        guard !isOver, case .string(let text) = message, let event = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any],
            event["type"] as? String != "error"
        else { return false }
        let isNew = written.take(event)
        guard !written.isOver else {
            guard let reply else { return false }  // the end of a sentence that is still being said
            let whole = written.heard
            end()
            reply(whole)
            return false
        }
        if isNew { onWords(written.heard) }
        return !isOver
    }

    private func fail() {
        guard !isOver else { return }
        let (reply, cut) = (reply, cut)
        end()
        reply?(cut)
    }
}
