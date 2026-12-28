import Foundation
import MaximusKit
import Network

/// One sentence on a connection of its own, so that none can get the words of another.
@MainActor final class Sentence {
    private struct Message {
        let data: Data
        var kind = NWProtocolWebSocket.Opcode.text
        var isLast = false
    }

    /// Sound that the program has not taken yet, 10 s. It is stuck then.
    private static let most = 320_000

    private let connection: NWConnection
    private let messages: AsyncStream<Message>
    private let queue: AsyncStream<Message>.Continuation
    private let isOurs: (UInt16) -> Bool
    private let onWords: (HeardWords) -> Void
    private let onVerdict: (_ isStuck: Bool) -> Void
    private let patience: Duration
    private var tasks: [Task<Void, Never>] = []
    private var written = Written()
    private var waiting = 0
    private var hasSound = false
    /// All of the sound is on its way. Without that, even an answer that calls itself the last one is not.
    private var hasSentAll = false
    private var isOver = false
    /// Nobody wants the answer any more. It still shows whether the program hangs.
    private var isLeft = false
    private var reply: ((HeardWords) -> Void)?

    /// - Parameters:
    ///   - isOurs: gets our own port of the connection. Before it says yes, no sound goes out and no word comes in.
    ///   - onVerdict: comes once at most, if the program has given the whole sentence, or is stuck.
    init(
        _ door: Helper.Door, patience: Duration, isOurs: @escaping (UInt16) -> Bool, onWords: @escaping (HeardWords) -> Void,
        onVerdict: @escaping (_ isStuck: Bool) -> Void
    ) {
        let web = NWProtocolWebSocket.Options()
        web.autoReplyPing = true
        web.setAdditionalHeaders([("Authorization", "Bearer \(door.key)")])
        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        let how = NWParameters(tls: nil, tcp: tcp)
        how.preferNoProxies = true  // one that is set for something else must not get the sound or the key
        how.defaultProtocolStack.applicationProtocols.insert(web, at: 0)
        connection = NWConnection(to: .url(door.url("ws", "/v1/audio/transcriptions/realtime")), using: how)
        (self.patience, self.isOurs, self.onWords, self.onVerdict) = (patience, isOurs, onWords, onVerdict)
        (messages, queue) = AsyncStream.makeStream(of: Message.self)
        queue.yield(Message(data: Data(#"{"type":"session.update","session":{"sample_rate":16000,"language":"auto","automatic_punctuation":true}}"#.utf8)))
        connection.stateUpdateHandler = { [weak self] state in MainActor.assumeIsolated { self?.changed(state) } }
        connection.start(queue: .main)
    }

    private func changed(_ state: NWConnection.State) {
        switch state {
        case .ready:
            guard !isOver, case .hostPort(_, let port)? = connection.currentPath?.localEndpoint, isOurs(port.rawValue) else { return fail() }
            tasks.append(Task { [weak self, messages] in for await message in messages { guard await self?.send(message) == true else { return } } })
            receive()
        case .waiting, .failed, .cancelled: fail()
        default: break
        }
    }

    private func send(_ message: Message) async -> Bool {
        guard !isOver else { return false }
        if message.isLast { hasSentAll = true }
        let context = NWConnection.ContentContext(identifier: "message", metadata: [NWProtocolWebSocket.Metadata(opcode: message.kind)])
        let isSent = await withCheckedContinuation { over in
            connection.send(content: message.data, contentContext: context, completion: .contentProcessed { over.resume(returning: $0 == nil) })
        }
        if message.kind == .binary { waiting -= message.data.count }
        if !isSent { fail() }
        return isSent
    }

    private func receive() {
        connection.receiveMessage { [weak self] data, context, _, error in
            let kind = (context?.protocolMetadata(definition: NWProtocolWebSocket.definition) as? NWProtocolWebSocket.Metadata)?.opcode
            MainActor.assumeIsolated {
                guard let self else { return }
                // The program asks every 30 seconds whether anybody is there. macOS answers that by itself.
                let goesOn = kind == .ping || kind == .pong || kind == .text && data.map(self.read) == true
                if error == nil, goesOn { self.receive() } else { self.fail() }
            }
        }
    }

    /// As both programs take it: 16 bits a sample.
    static func bytes(of samples: [Float]) -> Data {
        samples.map { Int16(max(-1, min(1, $0.isFinite ? $0 : 0)) * 32_767).littleEndian }.withUnsafeBytes { Data($0) }
    }

    func hear(_ samples: [Float]) {
        guard !isOver, !isLeft, reply == nil, !samples.isEmpty else { return }
        let sound = Self.bytes(of: samples)
        waiting += sound.count
        guard waiting <= Self.most else { return fail(isStuck: true) }
        hasSound = true
        written.hear(samples)
        queue.yield(Message(data: sound, kind: .binary))
    }

    func finish(_ reply: @escaping (HeardWords) -> Void) {
        guard !isOver, !isLeft else { return reply(cut) }
        // The person went on after the end, as in "yes ... but not that". What came after the first `finish` was not heard, so
        // its answer must not count for all of it.
        if let first = self.reply {
            let cut = cut
            end()
            first(cut)
            return reply(cut)
        }
        guard hasSound else {
            end()
            return reply(HeardWords(""))
        }
        self.reply = reply
        queue.yield(Message(data: Data(#"{"type":"input_audio_buffer.commit"}"#.utf8), isLast: true))
        queue.finish()
        // Whoever asked gives up earlier. This only lets go of a program that is stuck, and keeps the sentence until then.
        tasks.append(
            Task { [patience] in
                try? await Task.sleep(for: patience)
                if !Task.isCancelled { fail(isStuck: true) }
            })
    }

    /// Nobody wants the rest. A `finish` that still waits gets no reply. If the program was asked for the end, the connection stays
    /// until that comes: otherwise nobody would learn that it never does.
    func end() {
        guard !isOver, !isLeft else { return }
        if reply == nil { close() } else { (isLeft, reply) = (true, nil) }
    }

    private func close() {
        (isOver, reply) = (true, nil)
        queue.finish()
        tasks.forEach { $0.cancel() }
        let context = NWConnection.ContentContext(identifier: "end", metadata: [NWProtocolWebSocket.Metadata(opcode: .close)])
        connection.send(content: nil, contentContext: context, completion: .idempotent)
        connection.cancel()
    }

    private var cut: HeardWords { HeardWords(written.heard.text, words: written.heard.words, isCut: true) }

    /// Whether there is more to come.
    private func read(_ message: Data) -> Bool {
        guard !isOver, let event = try? JSONSerialization.jsonObject(with: message) as? [String: Any], event["type"] as? String != "error" else { return false }
        let isNew = written.take(event)
        guard !written.isOver else {
            guard reply != nil || isLeft, hasSentAll else { return false }  // the end of a sentence that is still being said
            let (reply, whole) = (reply, written.heard)
            close()
            onVerdict(false)
            reply?(whole)
            return false
        }
        if isNew, !isLeft { onWords(written.heard) }
        return !isOver
    }

    private func fail(isStuck: Bool = false) {
        guard !isOver else { return }
        let (reply, cut) = (reply, cut)
        close()
        if isStuck { onVerdict(true) }
        reply?(cut)
    }
}
