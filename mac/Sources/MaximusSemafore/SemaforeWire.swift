import Foundation
import MaximusKit
import MaximusLink
import SemaforeClient
import os

/// One session of the client library. It never comes back by itself after a lost connection: ``ServerConnection`` makes a
/// new one, because the contract has its own way to go on with the same task.
@MainActor public final class SemaforeWire: Wire {
    public var onEvent: ((WireEvent) -> Void)?

    private let place: ServerPlace
    private let token: ServerToken?
    private var work: Task<Void, Never>?
    private var line: Open?
    private let log = Logger(subsystem: "inc.semafore.maximus", category: "connection")

    private struct Open {
        let session: AgentSession
        let screen: PictureTrack
        let microphone: AudioTrack
        /// When the device's clock was 0, as the client counts. It counts from the start of the session by itself, and the
        /// contract wants one clock for pictures, words and the pointer.
        let origin: ContinuousClock.Instant
        var pictures = 0
        var pieces = 0
    }

    public init(place: ServerPlace, token: ServerToken?) {
        self.place = place
        self.token = token
    }

    static var options: SessionOptions {
        var options = SessionOptions(
            required: [.textControl, .appEvents, .videoInput, .audioInput], optional: [.inputTranscript])
        options.reconnect = .never
        // Nothing that was dropped may leave during a goodbye.
        options.closeTimeout = .zero
        options.keepAlive?.interval = .seconds(5)
        options.keepAlive?.timeout = .seconds(5)
        // The app reads them on its main thread, which can be busy for a moment.
        options.receiveQueue.events = 2048
        return options
    }

    public func open() {
        guard work == nil else { return }
        let endpoint = AgentEndpoint(url: place.url, grant: token?.reveal())
        work = Task { [weak self] in
            do {
                let (session, start) = try await Self.dial(endpoint)
                guard let self, !Task.isCancelled else { return session.close() }
                try begin(session, start)
                for await event in session.events {
                    guard !Task.isCancelled else { return }
                    receive(event)
                }
            } catch {
                guard !Task.isCancelled else { return }
                self?.failed(error)
            }
        }
    }

    /// Away from the main thread, so that the start of the session is known to the millisecond.
    private nonisolated static func dial(_ endpoint: AgentEndpoint) async throws -> (AgentSession, ContinuousClock.Instant) {
        let session = try await AgentSession.connect(options: options) { endpoint }
        return (session, .now)
    }

    private func begin(_ session: AgentSession, _ start: ContinuousClock.Instant) throws {
        line = Open(
            session: session, screen: try session.openPictures("screen"), microphone: try session.openAudio("mic"), origin: start)
        let limits = session.welcome.limits
        onEvent?(
            .opened(WireLimits(picturesPerSecond: limits.picturesPerSecond, pictureBytes: line?.screen.maxBytes ?? 0)))
    }

    public func close() {
        onEvent = nil
        work?.cancel()
        // The client drops a waiting picture for certain only when its track closes.
        _ = try? line?.screen.close()
        line?.session.close()
        line = nil
    }

    // MARK: Sending

    public func send(track: String, _ message: MaximusKit.JSONValue) throws(WireError) {
        guard let line else { throw .closed }
        try Self.translating { try line.session.send(json: message, on: track) }
    }

    public func send(picture: Data, takenAt ms: UInt64) throws(WireError) {
        guard let line else { throw .closed }
        let taken = line.origin.advanced(by: .milliseconds(Int64(clamping: ms)))
        try Self.translating { try line.screen.send(picture, capturedAt: taken) }
        self.line?.pictures += 1
    }

    public func send(sound: [Float]) throws(WireError) {
        guard let line else { throw .closed }
        try Self.translating { try line.microphone.send(sound) }
        // The client cuts long sound into pieces of 100 ms.
        self.line?.pieces += (sound.count + 1599) / 1600
    }

    /// How many pictures the client library was given.
    var given: Int { line?.pictures ?? 0 }

    public var hasPicture: Bool { line.map { $0.screen.statistics.left < $0.pictures } ?? false }
    public var hasSound: Bool { line.map { $0.microphone.statistics.left < $0.pieces } ?? false }

    private static func translating(_ send: () throws -> Void) throws(WireError) {
        do {
            try send()
        } catch AgentError.messageTooLarge {
            throw .tooLarge
        } catch AgentError.queueFull {
            throw .full
        } catch {
            throw .closed
        }
    }

    // MARK: Receiving

    private func receive(_ event: AgentEvent) {
        switch event {
        case .appEvent(let event):
            guard let message = try? event.data.decode(MaximusKit.JSONValue.self) else {
                return log.error("a message could not be read: \(event.topic, privacy: .public)")
            }
            onEvent?(.message(topic: event.topic, message))
        case .inputSpeech(let speech) where speech.trackID == "mic":
            switch speech.state {
            case .started: onEvent?(.speech(.started, text: ""))
            case .ended: onEvent?(.speech(.ended, text: ""))
            case .unknown: break
            }
        case .inputTranscript(let words) where words.trackID == "mic" && !words.isLast:
            onEvent?(.speech(.partial, text: words.text))
        case .observationGap(let gap):
            log.notice("the server did not use \(gap.trackID, privacy: .public): \(gap.reason, privacy: .public)")
        case .runtimeError(let error):
            log.error("the server reports \(error.code, privacy: .public)")
        case .closed(let reason): ended(Self.outcome(of: reason))
        default: break
        }
    }

    private func failed(_ error: any Error) { ended(Self.outcome(of: error, hadToken: token != nil)) }

    private func ended(_ outcome: WireEvent) {
        let tell = onEvent
        close()
        tell?(outcome)
    }

    // MARK: What an end means for the person

    static func outcome(of reason: CloseReason) -> WireEvent {
        switch reason {
        case .protocolViolation: .lost("The server said something that could not be read")
        case .receiveOverflow: .lost("The server sent too much at once")
        case .endedByServer: .lost("The server ended the connection")
        case .requested, .connectionLost: .lost("The connection was lost")
        }
    }

    static func outcome(of error: any Error, hadToken: Bool) -> WireEvent {
        switch error {
        case AgentError.admissionRefused(let refusal):
            switch refusal.status {
            case 401, 403:
                .refused(hadToken ? "The token was not accepted." : "The server asks for a token. Enter it in Settings.")
            case 300..<400: .refused("The address leads to another one. Enter that one in Settings.")
            case 408, 425, 429, 500...: .lost("The server is busy or not ready")
            // It may only be starting, or something in front of it answers for the moment.
            default: .lost("There is no Maximus server at this address")
            }
        case AgentError.refused: .refused("The server does not offer what Maximus needs. It may be too old.")
        case AgentError.invalidArgument: .refused("The address or the token cannot be used.")
        case AgentError.protocolViolation: .lost("Something else than a Maximus server answers at this address")
        default: .lost("The server does not answer")
        }
    }
}

extension TrackStatistics {
    /// No longer in the client, one way or the other.
    fileprivate var left: Int { sent + dropped }
}

extension ServerConnection {
    /// A connection to a real server.
    public static func semafore(to place: ServerPlace, token: ServerToken?, clock: any SessionClock) -> ServerConnection {
        ServerConnection(clock: clock) { SemaforeWire(place: place, token: token) }
    }
}
