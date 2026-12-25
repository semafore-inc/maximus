import Foundation
import MaximusKit
import MaximusLink
import SemaforeClient
import os

/// One session of the client library. It never comes back by itself after a lost connection: ``ServerConnection`` makes a
/// new one, because the contract has its own way to go on with the same task.
@MainActor public final class SemaforeWire: Wire {
    public var onEvent: ((WireEvent) -> Void)?

    private let place: ServerPlace?
    private let token: ServerToken?
    /// In place of the two above, for a server that wants something new each time.
    private let entry: (any ServerEntry)?
    private var work: Task<Void, Never>?
    private var line: Open?
    private var last = 0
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

    public init(place: ServerPlace, token: ServerToken?) { (self.place, self.token, entry) = (place, token, nil) }
    public init(entry: any ServerEntry) { (place, token, self.entry) = (nil, nil, entry) }

    static var options: SessionOptions {
        var options = SessionOptions(
            required: [.textControl, .appEvents, .videoInput, .audioInput], optional: [.inputTranscript, .videoAreas])
        options.reconnect = .never
        // Nothing that was dropped may leave during a goodbye.
        options.closeTimeout = .zero
        options.keepAlive?.interval = .seconds(5)
        options.keepAlive?.timeout = .seconds(5)
        // The app reads them on its main thread, which can be busy for a moment.
        options.receiveQueue.events = 2048
        options.receiveQueue.messageBytes = Intake.messageBytes
        return options
    }

    public func open(picturesAfter last: Int) {
        guard work == nil else { return }
        self.last = last
        let (entry, fixed) = (entry, place.map { ServerAccess(place: $0, token: token) })
        // Not on the main thread. Only what is small and read already goes there, one thing at a time.
        work = Task.detached(priority: .userInitiated) { [weak self] in
            do {
                let entrance = try await entry?.enter()
                guard let access = entrance?.access ?? fixed else { return }
                let (session, start) = try await Self.dial(AgentEndpoint(url: access.place.url, grant: access.token?.reveal()))
                // Even if nobody wants the session any more, because the service counts it.
                if let entrance { Task { await entrance.opened(session.platformSessionID) } }
                guard try await self?.begin(session, start) == true else { return session.close() }
                try await Self.read(session.events) { [weak self] in await self?.receive($0) }
            } catch {
                guard !Task.isCancelled else { return }
                await self?.failed(error)
            }
        }
    }

    /// Hands on one event at a time, and never more than the ``Allowance``.
    nonisolated static func read<Events: AsyncSequence>(
        _ events: Events, hand: @Sendable (Intake) async -> Void
    ) async throws where Events.Element == AgentEvent {
        var allowance = Allowance(at: .now)
        for try await event in events {
            guard !Task.isCancelled else { return }
            let found = Intake.read(event)
            if found != .nothing { await hand(found) }
            // Each message counts, also one that is of no use, because reading it took time as well.
            let wait = allowance.take(bytes: found.bytes, at: .now)
            if wait > .zero { try await Task.sleep(for: wait) }
        }
    }

    /// Away from the main thread, so that the start of the session is known to the millisecond.
    private nonisolated static func dial(_ endpoint: AgentEndpoint) async throws -> (AgentSession, ContinuousClock.Instant) {
        let session = try await AgentSession.connect(options: options) { endpoint }
        return (session, .now)
    }

    /// False if nobody wants the connection any more.
    private func begin(_ session: AgentSession, _ start: ContinuousClock.Instant) throws -> Bool {
        guard !Task.isCancelled else { return false }
        line = Open(
            session: session, screen: try session.openPictures("screen", after: last), microphone: try session.openAudio("mic"), origin: start)
        let limits = session.welcome.limits
        onEvent?(
            .opened(
                WireLimits(
                    picturesPerSecond: limits.picturesPerSecond, pictureBytes: line?.screen.maxBytes ?? 0,
                    takesAreas: line?.screen.takesAreas ?? false)))
        return true
    }

    public func close() {
        onEvent = nil
        work?.cancel()
        guard let line else { return }
        line.screen.discardWaiting()
        line.microphone.discardWaiting()
        line.session.close()
        // Nothing waits any more, so no other picture gets a number.
        last = line.screen.lastSeq
        self.line = nil
    }

    // MARK: Sending

    public func send(track: String, _ message: MaximusKit.JSONValue) throws(WireError) {
        guard let line else { throw .closed }
        try Self.translating { try line.session.send(json: message, on: track) }
    }

    public func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool {
        guard let line else { throw .closed }
        let taken = line.origin.advanced(by: .milliseconds(Int64(clamping: ms)))
        var isSent = true
        try Self.translating {
            switch picture {
            case .still(let data): try line.screen.send(data, capturedAt: taken)
            case .whole(let data, let size):
                try line.screen.sendFull(data, width: size.width, height: size.height, capturedAt: taken)
            case .areas(let areas):
                isSent = try line.screen.sendAreas(areas.map(ChangedArea.init), capturedAt: taken)
            }
        }
        if isSent { self.line?.pictures += 1 }
        return isSent
    }

    public var needsWhole: Bool { line?.screen.needsFull ?? true }

    public func send(sound: [Float]) throws(WireError) {
        guard let line else { throw .closed }
        try Self.translating { try line.microphone.send(sound) }
        // The client cuts long sound into pieces of 100 ms.
        self.line?.pieces += (sound.count + 1599) / 1600
    }

    /// How many pictures the client library was given.
    var given: Int { line?.pictures ?? 0 }

    public var lastPicture: Int { line?.screen.lastSeq ?? last }
    public func takeBackPicture() -> Bool { line?.screen.discardWaiting() ?? false }
    public func takeBackSound() -> Bool { line?.microphone.discardWaiting() ?? false }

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

    private func receive(_ found: Intake) {
        // The server chooses these words, so they could hold anything.
        switch found {
        case .event(let event): onEvent?(event)
        case .closed(let reason):
            let outcome = Self.outcome(of: reason)
            if case .waiting = outcome { entry?.hadToWait() }
            ended(outcome)
        case .gap(let track, let reason): log.notice("the server did not use \(track, privacy: .private): \(reason, privacy: .private)")
        case .report(let code): log.error("the server reports \(code, privacy: .private)")
        case .unreadable: log.error("a message could not be read")
        case .nothing: break
        }
    }

    private func failed(_ error: any Error) {
        switch error {
        case let problem as EntryProblem: ended(problem.event)
        case AgentError.admissionRefused(let refusal) where [429, 503].contains(refusal.status):
            entry?.hadToWait()
            ended(Self.outcome(of: error, hadToken: token != nil))
        case AgentError.admissionRefused(let refusal) where (300..<500).contains(refusal.status) && ![408, 425, 429].contains(refusal.status):
            ended(entry?.turnedAway(status: refusal.status) ?? Self.outcome(of: error, hadToken: token != nil))
        default: ended(Self.outcome(of: error, hadToken: token != nil))
        }
    }

    private func ended(_ outcome: WireEvent) {
        let tell = onEvent
        close()
        tell?(outcome)
    }

    // MARK: What an end means for the person

    private static func words(_ code: Int, _ reason: String) -> String { "\(reason) (\(code))" }

    static func outcome(of reason: CloseReason) -> WireEvent {
        switch reason {
        case .protocolViolation: .ended("The server said something that could not be read")
        case .receiveOverflow: .ended("The server sent too much at once")
        case .endedByServer(1008, "max_duration"): .moved
        case .endedByServer: .lost("The server ended the connection")
        // The client library hands on these two codes only in its words for the person. If those change, the connection is lost
        // like any other. `OutcomeTests` would notice.
        case .connectionLost(Self.words(1001, "server_stopping")): .moved
        case .connectionLost(Self.words(1013, "making_room")): .waiting(.madeRoom, askAgain: nil)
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
            // The client library does not hand on the body, which could say more.
            case 503: .waiting(.starting(minutes: nil), askAgain: refusal.retryAfterSeconds.map(Double.init))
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

extension ChangedArea {
    fileprivate init(_ area: PictureArea) {
        self.init(x: area.x, y: area.y, width: area.width, height: area.height, image: area.data)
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

    /// A connection to a server that lets the app in anew each time.
    public static func semafore(through entry: any ServerEntry, clock: any SessionClock) -> ServerConnection {
        ServerConnection(clock: clock) { SemaforeWire(entry: entry) }
    }
}
