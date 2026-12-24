import Foundation
import MaximusKit

/// Joins the session to a server. It makes a new connection whenever one is lost, and carries no request, sound or
/// picture over from the old one: the core knows what is unfinished, and says so itself.
///
/// The client library cannot take back what it was given. So at most one picture and one short piece of sound are handed
/// over at a time, and only when they can leave at once. Everything else waits here, where it can be dropped.
///
/// If one of the two is stuck and has to be dropped, only the end of the connection does that. The core does not know of
/// such an end beforehand, so what it said about the past just before, such as `stop`, goes over the next one: see ``Fact``.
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

    /// What happened, as the core told it. Hearing it twice changes nothing for a server, and not hearing it does.
    private struct Fact {
        let track: String
        /// As the core gave it, with the app's own numbers for pictures.
        let payload: JSONValue
        let at: UInt64

        /// `asked` and typed words are requests. The core sends again those that still count, and no others may come back.
        /// A pause ends with its connection, so `takeover` and `resume` mean nothing on the next one.
        static func isOne(_ track: String, _ payload: JSONValue) -> Bool {
            switch track {
            case "maximus.result": true
            case "maximus.control": ["stop", "clear_memory"].contains(payload["event"]?.string)
            default: false
            }
        }
    }
    /// While nothing is stuck, a connection that is up shows at least this often that everything before was read: see
    /// `SemaforeWire.options`.
    static let doubtMs: UInt64 = 15_000
    /// How long the reason for an end may take to come.
    static let endMs: UInt64 = 500
    /// More than one stop can bring: the core has at most 64 steps waiting.
    static let mostFacts = 256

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
    private var isEnding = false
    /// When the client library got the last picture and the last piece of sound.
    private var pictureGivenAt: UInt64 = 0
    private var soundGivenAt: UInt64 = 0
    /// Handed to this connection, the oldest first. The newest may not have arrived.
    private var told: [Fact] = []
    /// For the next connection, right after its hello.
    private var owed: [Fact] = []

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
        owed = []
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
        told = []
        isEnding = false
        (pictureFrom, holdUntil, nextLook) = (0, 0, nil)
    }

    private func opened(_ limits: WireLimits) {
        self.limits = limits
        openedAt = clock.nowMs
        onEvent?(.link(.connected))
        onEvent?(.connection(up: true))
    }

    /// The app ends the connection itself, and tries again after a while.
    private func giveUp(_ why: String) {
        keepFacts()
        lost(why)
    }

    /// Before the app ends a connection itself. After any other end, the core's hello and `waiting` say all there is.
    private func keepFacts() {
        let doubt = arrivedBefore
        // Those that wait already are newer: the connection had ended when they came. An old `clear_memory` must not come
        // again, or the server forgets what it learned since.
        owed = (told.filter { $0.at >= doubt } + owed).suffix(Self.mostFacts)
        told = []
    }

    private func owe(_ fact: Fact) { owed = (owed + [fact]).suffix(Self.mostFacts) }

    /// What the client library got before may be taken as arrived. Behind something that is stuck nothing gets through, even if
    /// the server goes on sending, so it counts from there.
    private var arrivedBefore: UInt64 {
        let stuck = [wire?.hasPicture == true ? pictureGivenAt : nil, wire?.hasSound == true ? soundGivenAt : nil].compactMap(\.self).min()
        let sure = stuck ?? clock.nowMs
        return sure > Self.doubtMs ? sure - Self.doubtMs : 0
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
        keepFacts()
        end()
        onEvent?(.link(.connecting))
        onEvent?(.connection(up: false))
        guard isWanted, wire == nil else { return }
        open()
    }

    // MARK: From the server

    private func receive(_ event: WireEvent) {
        // `WireEvent.topics` names all of these.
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
        let isFact = Fact.isOne(track, payload)
        // The core has not heard yet that the connection is gone, or it would keep this itself.
        guard limits != nil else {
            if isFact, isWanted { owe(Fact(track: track, payload: payload, at: clock.nowMs)) }
            return
        }
        if isFact { told.append(Fact(track: track, payload: payload, at: clock.nowMs)) }
        if told.count > 2 * Self.mostFacts { told = told.suffix(Self.mostFacts) }
        switch track {
        case "maximus.hello":
            hand(track, payload)
            let late = owed
            owed = []
            late.forEach { send(track: $0.track, payload: $0.payload) }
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
            giveUp("The connection is too slow")
        } catch {
            // It has ended. This one surely did not arrive.
            if Fact.isOne(track, message), let fact = told.popLast() { owe(fact) }
            endSoon()
        }
    }

    /// The client library says that a connection has ended only after all that the server sent before. That can take a while,
    /// and steps from a server that is gone must not go on for so long.
    private func endSoon() {
        guard !isEnding else { return }
        isEnding = true
        let mine = turn
        clock.at(clock.nowMs + Self.endMs) { [weak self] in
            guard let self, turn == mine else { return }
            lost("The connection was lost")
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
        if sound.count > Self.mostSound { giveUp("The connection is too slow") }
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
            soundGivenAt = clock.nowMs
            do { try wire.send(sound: piece) } catch .full { return giveUp("The connection is too slow") } catch { return }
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
            pictureGivenAt = clock.nowMs
            try wire.send(picture: data, takenAt: picture.takenAt)
            numbers.add(picture.frame.number)
            pictureFrom = clock.nowMs + UInt64((1000 / Double(limits.picturesPerSecond)).rounded(.up))
        } catch {
            // It is closing. The event that says so follows.
        }
    }
}

extension JSONValue {
    /// The same message with another whole number in one field, if it has a number there. One that is no whole number, or
    /// too large for one, counts as 0.
    func changing(_ field: String, _ change: (Int) -> Int) -> JSONValue {
        guard case .object(var fields) = self, let old = fields[field], old.number != nil else { return self }
        fields[field] = .number(Double(change(old.int ?? 0)))
        return .object(fields)
    }
}
