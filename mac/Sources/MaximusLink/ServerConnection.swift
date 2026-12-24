import Foundation
import MaximusKit

/// Joins the session to a server. It makes a new connection whenever one is lost, and carries nothing over from the old
/// one: the core knows what is unfinished, and says so itself.
///
/// The client library cannot take back what it was given. So at most one picture and one short piece of sound are handed
/// over at a time, and only when they can leave at once. Everything else waits here, where it can be dropped.
@MainActor public final class ServerConnection: ServerLink {
    public var onEvent: ((ServerEvent) -> Void)?

    static let waits: [UInt64] = [500, 1000, 2000, 4000, 8000, 15_000]
    /// A connection that ends sooner counts as a failed one.
    static let shortLifeMs: UInt64 = 10_000
    /// How often to look whether something has left.
    static let lookMs: UInt64 = 5
    /// The system gives a picture at most every 100 ms. If none came for so long after a step, nothing has changed.
    static let settleMs: UInt64 = 150
    /// How long a picture may take to leave after its request has ended.
    static let leaveMs: UInt64 = 250
    /// 100 ms.
    static let soundPiece = 1600
    /// Two seconds. More than that means that the connection is too slow to talk over.
    static let mostSound = 32_000

    private struct Waiting {
        let frame: CapturedFrame
        let takenAt: UInt64
        /// Names the display, if it is not the first one.
        let note: JSONValue?
    }

    private let makeWire: @MainActor () -> any Wire
    private let encoder: any PictureEncoding
    private let clock: any SessionClock
    /// Between 0.75 and 1, so that not every app comes back at the same moment.
    private let spread: () -> Double

    private var isWanted = false
    private var wire: (any Wire)?
    /// Set while the connection is up.
    private var limits: WireLimits?
    private var failures = 0
    private var openedAt: UInt64 = 0
    /// Goes up with every connection, so nothing that was started for an old one counts.
    private var turn = 0

    private var numbers = PictureNumbers()
    private var waiting: Waiting?
    private var encoding: Waiting?
    /// Goes up whenever a picture that is being encoded must not leave.
    private var round = 0
    private var note: JSONValue?
    private var pictureFrom: UInt64 = 0
    private var holdUntil: UInt64 = 0
    private var sound: [Float] = []
    private var nextLook: UInt64?

    public init(
        encoder: any PictureEncoding = JPEGEncoder(), clock: any SessionClock,
        spread: @escaping () -> Double = { .random(in: 0.75...1) }, makeWire: @escaping @MainActor () -> any Wire
    ) {
        self.encoder = encoder
        self.clock = clock
        self.spread = spread
        self.makeWire = makeWire
    }

    // MARK: Connecting

    public func connect() {
        guard wire == nil else { return }
        onEvent?(.link(.connecting))
        // The core takes the connection as up until it is told.
        if !isWanted { onEvent?(.connection(up: false)) }
        isWanted = true
        failures = 0
        open()
    }

    public func disconnect() {
        isWanted = false
        end()
    }

    private func open() {
        end()
        let mine = turn
        let wire = makeWire()
        self.wire = wire
        wire.onEvent = { [weak self] event in
            guard let self, turn == mine else { return }
            receive(event)
        }
        wire.open()
    }

    /// Ends the connection, and forgets all that waited for it.
    private func end() {
        turn += 1
        round += 1
        wire?.onEvent = nil
        wire?.close()
        wire = nil
        limits = nil
        numbers = PictureNumbers()
        (waiting, encoding, note) = (nil, nil, nil)
        sound = []
        (pictureFrom, holdUntil, nextLook) = (0, 0, nil)
    }

    private func opened(_ limits: WireLimits) {
        self.limits = limits
        openedAt = clock.nowMs
        onEvent?(.link(.connected))
        onEvent?(.connection(up: true))
    }

    private func lost(_ why: String) {
        let wasUp = limits != nil
        let lasted = wasUp && clock.nowMs >= openedAt + Self.shortLifeMs
        end()
        failures = lasted ? 1 : failures + 1
        onEvent?(.link(.tryingAgain(why)))
        if wasUp { onEvent?(.connection(up: false)) }
        let mine = turn
        let wait = Double(Self.waits[min(failures, Self.waits.count) - 1]) * spread()
        clock.at(clock.nowMs + UInt64(wait)) { [weak self] in
            guard let self, turn == mine, isWanted else { return }
            open()
        }
    }

    private func refused(_ why: String) {
        let wasUp = limits != nil
        end()
        isWanted = false
        onEvent?(.link(.refused(why)))
        if wasUp { onEvent?(.connection(up: false)) }
    }

    /// The only way to take something back that the client library already has. The next connection is made at once.
    private func cut() {
        end()
        onEvent?(.link(.connecting))
        onEvent?(.connection(up: false))
        guard isWanted, wire == nil else { return }
        open()
    }

    // MARK: From the server

    private func receive(_ event: WireEvent) {
        switch event {
        case .opened(let limits): opened(limits)
        case .lost(let why): lost(why)
        case .refused(let why): refused(why)
        case .speech(let state, let text): onEvent?(.speech(state, text: text))
        case .message("maximus.ready", let message): onEvent?(.ready(message))
        case .message("maximus.task", let message): onEvent?(.task(message))
        case .message("maximus.say", let message): onEvent?(.say(message))
        case .message("maximus.action", let message):
            onEvent?(.action(message.changing("frame") { numbers.own(for: $0) }))
        // From a newer server. The contract asks to ignore it.
        case .message: break
        }
    }

    // MARK: To the server

    public func send(track: String, payload: JSONValue) {
        guard limits != nil else { return }
        switch track {
        // The picture may be replaced before it leaves, and gets its number only then.
        case "maximus.screen": note = payload
        case "maximus.result":
            hand(track, payload.changing("frame") { numbers.server(for: $0) })
            if ["done", "failed", "unknown"].contains(payload["status"]?.string) { holdOldPicture() }
        default: hand(track, payload)
        }
    }

    private func hand(_ track: String, _ message: JSONValue) {
        do {
            try wire?.send(track: track, message)
        } catch .tooLarge {
            onEvent?(.problem("That is too long to send. Please make it shorter."))
        } catch .full {
            lost("The connection is too slow")
        } catch {
            // It is closing. The event that says so follows.
        }
    }

    /// The server takes the next picture as proof of what the step did, and this one was taken before the step ended. It may
    /// only go once it is clear that no newer one comes, because then it still shows the screen as it is.
    private func holdOldPicture() {
        if let encoding, waiting == nil { waiting = encoding }
        encoding = nil
        round += 1
        guard waiting != nil else { return }
        holdUntil = clock.nowMs + Self.settleMs
        look()
    }

    public func send(_ frame: CapturedFrame) {
        defer { note = nil }
        guard limits != nil else { return }
        waiting = Waiting(frame: frame, takenAt: clock.nowMs, note: note)
        holdUntil = 0
        look()
    }

    public func send(samples: [Float]) {
        guard limits != nil else { return }
        sound += samples
        look()
        // Leaving out a part could turn "do not delete it" into "delete it". A lost connection is noticed.
        if sound.count > Self.mostSound { lost("The connection is too slow") }
    }

    public func drop(_ why: Dropping) {
        (waiting, encoding, note) = (nil, nil, nil)
        round += 1
        guard let wire, limits != nil else { return }
        switch why {
        case .requestOver:
            guard wire.hasPicture else { return }
            let mine = turn, count = numbers.count
            clock.at(clock.nowMs + Self.leaveMs) { [weak self] in
                guard let self, turn == mine, numbers.count == count, self.wire?.hasPicture == true else { return }
                cut()
            }
        case .appHidden: if wire.hasPicture { cut() }
        case .password, .stopped: if wire.hasPicture || wire.hasSound || !sound.isEmpty { cut() }
        }
    }

    // MARK: Handing over

    /// Hands over what can leave now, and looks again later if something has to wait.
    private func look() {
        giveSound()
        let next = givePicture()
        let again = [sound.isEmpty ? nil : clock.nowMs + Self.lookMs, next].compactMap(\.self).min()
        guard let again, again < nextLook ?? .max else { return }
        nextLook = again
        clock.at(again) { [weak self] in
            // Another look may have been set for an earlier time since.
            guard let self, nextLook == again else { return }
            nextLook = nil
            look()
        }
    }

    private func giveSound() {
        while let wire, limits != nil, !sound.isEmpty, !wire.hasSound {
            let piece = Array(sound.prefix(Self.soundPiece))
            sound.removeFirst(piece.count)
            do { try wire.send(sound: piece) } catch .full { return lost("The connection is too slow") } catch { return }
        }
    }

    /// Returns when to look again, if a picture still waits.
    private func givePicture() -> UInt64? {
        guard let wire, let limits, let next = waiting, encoding == nil else { return nil }
        let from = max(pictureFrom, holdUntil)
        guard clock.nowMs >= from else { return from }
        guard !wire.hasPicture else { return clock.nowMs + Self.lookMs }
        waiting = nil
        encoding = next
        let mine = round
        encoder.encode(next.frame.image, maxBytes: limits.pictureBytes) { [weak self] data in
            guard let self, round == mine else { return }
            encoding = nil
            give(next, data)
            look()
        }
        return nil
    }

    private func give(_ picture: Waiting, _ data: Data?) {
        guard let wire, let limits else { return }
        guard let data else {
            onEvent?(.problem("The picture of your screen is too large for this server."))
            return
        }
        if let note = picture.note { hand("maximus.screen", note.changing("frame") { _ in numbers.count + 1 }) }
        guard self.wire === wire else { return }
        do {
            try wire.send(picture: data, takenAt: picture.takenAt)
            numbers.add(picture.frame.number)
            pictureFrom = clock.nowMs + UInt64((1000 / Double(limits.picturesPerSecond)).rounded(.up))
        } catch {
            // It is closing. The event that says so follows.
        }
    }
}

extension JSONValue {
    /// The same message with another whole number in one field, if it has one there.
    func changing(_ field: String, _ change: (Int) -> Int) -> JSONValue {
        guard case .object(var fields) = self, let old = fields[field]?.int else { return self }
        fields[field] = .number(Double(change(old)))
        return .object(fields)
    }
}
