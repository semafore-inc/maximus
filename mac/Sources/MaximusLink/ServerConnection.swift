import Foundation
import MaximusKit

/// Joins the session to a server. It makes a new connection whenever one is lost, and carries no request, sound or
/// picture over from the old one: the core knows what is unfinished, and says so itself.
///
/// At most one picture and one short piece of sound are handed to the client library at a time, and only when they can
/// leave at once. Everything else waits here, where it can be dropped. The client library gives back what only waits there.
///
/// What is on its way cannot be taken back. If it is stuck, only the end of the connection stops it. The core does not know
/// of such an end beforehand, so what it said about the past just before, such as `stop`, goes over the next one: see
/// ``Fact``.
@MainActor public final class ServerConnection: ServerLink {
    public var onEvent: ((ServerEvent) -> Void)?

    static let waits: [UInt64] = [500, 1000, 2000, 4000, 8000, 15_000]
    /// A connection that ends sooner counts as a failed one.
    static let shortLifeMs: UInt64 = 10_000
    static let movingMs: UInt64 = 2000
    /// How often to look whether something has left.
    static let lookMs: UInt64 = 5
    /// The system gives a picture at most every 100 ms. If none came for so long after a step, nothing has changed.
    static let settleMs: UInt64 = 150
    /// For how long a picture is wanted at once after the person or a step did something. If none was taken by then, nothing
    /// changed on the screen.
    static let freshMs: UInt64 = 1000
    /// How long something that is on its way may take to leave after it was dropped.
    static let leaveMs: UInt64 = 250
    /// What waits in the client library for so long, although it could leave at once, waits behind something that is stuck.
    static let clogMs: UInt64 = 50
    /// 100 ms.
    static let soundPiece = 1600
    /// Two seconds. More than that means that the connection is too slow to talk over.
    static let mostSound = 32_000
    /// The microphone never gives half a second at once.
    static let atOnce = 8_000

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
        /// How many connections it was handed to before this one.
        var repeats = 0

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
    /// One of so many connections will have brought it. There is an end, because the server forgets again at every `clear_memory`.
    static let mostRepeats = 10

    private let makeWire: @MainActor () -> any Wire
    private let encoder: any PictureEncoding
    private let clock: any SessionClock
    /// Whether it stops asking a server that does not start, see ``ServerWait/patienceMs``.
    private let hasLimit: Bool
    /// Between 0.75 and 1, so that not every app comes back at the same moment.
    private let spread: () -> Double

    /// How long the app has waited for a server that has no place, and for how long it goes on by itself.
    private struct Patience {
        var ms: UInt64
        var spent: UInt64 = 0
        /// Up to when the time is counted.
        var seen: UInt64
        /// What was spent when the last attempt began.
        var atOpen: UInt64 = 0
        var isRunning = true
        /// The server has said how long it needs.
        var isTold = false
        var isOver: Bool { spent >= ms }

        init(ms: UInt64, seen: UInt64) { (self.ms, self.seen) = (ms, seen) }
        static let stepMs: UInt64 = 5000
    }

    private var isWanted = false
    /// The server is starting or full. It stays known when nobody wants the connection for a moment.
    private var pause: (why: ServerWait, until: UInt64)?
    private var patience: Patience?
    /// Goes up with every look at the time, so that only the newest counts.
    private var looks = 0
    /// The server has taken this call, and does not answer it yet.
    private var isHeld = false
    private var wire: (any Wire)?
    /// Set while the connection is up.
    private var limits: WireLimits?
    private var failures = 0
    private var openedAt: UInt64 = 0
    /// Goes up with every connection, so nothing that was started for an old one counts.
    private var turn = 0

    private var numbers = PictureNumbers()
    /// The names of the controls in a picture that has not left yet.
    private var names: JSONValue?
    /// The number of the last picture that left, over any connection.
    private var lastPicture = 0
    /// The highest number that a result named. The server takes only higher ones as proof of what the step did.
    private var named = 0
    /// The number of the last picture that the server was told to expect from another display.
    private var announced = 0
    /// The newest that the core named.
    private var epoch = 0
    /// The last picture that was handed over to this connection, to send only what changed since. It is forgotten whenever
    /// something is dropped, so that nothing which must not leave any more is even compared with.
    private var basis: PictureBasis?
    /// The picture on the screen, if only its areas were handed over. Forgotten together with ``basis``.
    private var shown: Waiting?
    /// The app's number of the newest picture that has to be a full one, or be followed by one, until one was handed over.
    private var wholeFrom: Int?
    /// Which display the newest picture shows.
    private var display = 0
    /// The largest picture that the server wants, if it says so. It counts for one connection.
    private var pictureLimit: PictureSize?
    /// The most bytes of a sharp view that the server takes, if it takes any. It counts for one connection.
    private var detailLimit: Int?
    /// Goes up with every sharp view, so that only the newest is made.
    private var detailRound = 0
    /// Counts those that left, so that the server can tell their parts apart.
    private var details = 0
    /// When the parts of the last one were handed to the client library. They wait there in line, and cannot be taken back.
    private var detailGivenAt: UInt64?
    /// What a server may ask for. A smaller one shows nothing sharply.
    static let detailBytes = 8192...(1 << 20)
    /// The server takes a view in this many parts at most.
    static let mostDetailParts = 16
    /// For how long the parts of a view may still wait in the client library, also on a slow connection.
    static let detailLeaveMs: UInt64 = 3000
    /// How much of a sharp view goes into one message. The runtime takes 16 KiB, and these become 12,000 characters.
    static let detailPiece = 9000
    private var waiting: Waiting?
    private var encoding: Waiting?
    /// Goes up whenever a picture that is being encoded must not leave.
    private var round = 0
    private var note: JSONValue?
    private var pictureFrom: UInt64 = 0
    /// From when the server takes the next picture, whatever the live view asked for.
    private var serverFrom: UInt64 = 0
    /// A picture that was taken from this moment on does not wait for the pace of the live view, until the wish is over.
    private var fresh: (from: UInt64, until: UInt64)?
    /// The time between two pictures that the live view asks for, on top of what the server's connection allows.
    private var paceMs: UInt64 = 0
    /// The app's number of the newest picture that came for this connection, whether or not it was handed over.
    private var newest = 0
    private var holdUntil: UInt64 = 0
    private var sound: [Float] = []
    /// How much of it may wait. More than usual after a sentence that was held back came all at once, until that has left.
    private var soundRoom = mostSound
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
        encoder: any PictureEncoding = JPEGEncoder(), clock: any SessionClock, hasLimit: Bool = false,
        spread: @escaping () -> Double = { .random(in: 0.75...1) }, makeWire: @escaping @MainActor () -> any Wire
    ) {
        self.encoder = encoder
        self.clock = clock
        self.hasLimit = hasLimit
        self.spread = spread
        self.makeWire = makeWire
    }

    // MARK: Connecting

    public func connect() {
        guard wire == nil else { return }
        if !isWanted { patience = nil }
        // The server said when to ask again. It is asked no sooner, whoever presses what.
        if let pause, pause.until > clock.nowMs {
            onEvent?(.link(.waiting(pause.why)))
            guard !isWanted else { return }
            _ = isPatient(pause.why)
            onEvent?(.connection(up: false))
            isWanted = true
            return askAgain(at: pause.until)
        }
        onEvent?(.link(.connecting))
        // The core takes the connection as up until it is told.
        if !isWanted { onEvent?(.connection(up: false)) }
        isWanted = true
        failures = 0
        open()
    }

    /// The server has no place yet. That is no failure, so the waits after one do not grow.
    private func mustWait(_ why: ServerWait, _ seconds: Double?) {
        let wasUp = limits != nil
        guard isPatient(why) else { return loseHope(why) }
        end()
        // From 1 to 1.2.
        let until = clock.nowMs + why.pauseMs(seconds, spread: 1 + (1 - spread()) * 0.8)
        pause = (why, until)
        onEvent?(.link(.waiting(why)))
        if wasUp { onEvent?(.connection(up: false)) }
        askAgain(at: until)
    }

    /// The server takes its time to answer, most likely because it is starting. The same attempt goes on.
    private func held() {
        guard limits == nil else { return }
        isHeld = true
        // It may have said before how long.
        let why: ServerWait =
            switch pause?.why {
            case .starting(let minutes): .starting(minutes: minutes)
            case .held: .held(isLong: true)
            default: .held(isLong: false)
            }
        guard isPatient(why) else { return loseHope(why) }
        onEvent?(.link(.waiting(why)))
        guard why == .held(isLong: false) else { return }
        let mine = turn
        clock.at(clock.nowMs + ServerWait.promisedMs) { [weak self] in
            guard let self, turn == mine, limits == nil else { return }
            onEvent?(.link(.waiting(.held(isLong: true))))
        }
    }

    /// That nobody answered one call for long says nothing about a call that is made anew. What a server said itself still counts.
    private func forgetHold() {
        if case .held = pause?.why { pause = nil }
    }

    /// Whether to go on by itself. All waits in a row count as one, whatever they were for.
    private func isPatient(_ why: ServerWait) -> Bool {
        guard hasLimit, let ms = why.patienceMs else { return true }
        count()
        var now = patience ?? Patience(ms: ms, seen: clock.nowMs)
        if !now.isRunning { (now.isRunning, now.seen) = (true, clock.nowMs) }
        // Only the first time that the server names counts, or it could go on for ever with "one more minute".
        if case .starting(_?) = why, !now.isTold { (now.ms, now.isTold) = (max(now.ms, now.spent + ms), true) }
        patience = now
        guard !now.isOver else { return false }
        look(why)
        return true
    }

    /// The end can come while nothing is heard.
    private func look(_ why: ServerWait) {
        guard let patience else { return }
        looks += 1
        let mine = looks, left = patience.isOver ? Patience.stepMs : patience.ms - patience.spent
        clock.at(clock.nowMs + min(left, Patience.stepMs)) { [weak self] in
            guard let self, looks == mine, isWanted, limits == nil, self.patience?.isRunning == true else { return }
            count()
            // An attempt that has not come through to the server yet says itself how it went.
            if self.patience?.isOver == true, wire == nil || isHeld { loseHope(why) } else { look(why) }
        }
    }

    /// Nobody waited while the Mac was asleep, and then a step takes much longer.
    private func count() {
        guard var now = patience, now.isRunning else { return }
        now.spent += min(clock.nowMs - now.seen, 2 * Patience.stepMs)
        now.seen = clock.nowMs
        patience = now
    }

    /// There is no way to the server, so nobody knows whether it has started. This attempt does not count either.
    private func stopCounting() {
        count()
        guard var now = patience, now.isRunning else { return }
        (now.spent, now.isRunning) = (min(now.spent, now.atOpen), false)
        patience = now
    }

    /// Whoever tries again after all that time may ask at once.
    private func loseHope(_ why: ServerWait) {
        (pause, patience) = (nil, nil)
        refused(why.overWords)
    }

    /// The person hears of a planned end only if the next connection takes a while.
    private func moved() {
        // Again and again is not as planned.
        guard limits != nil, clock.nowMs >= openedAt + Self.shortLifeMs else { return lost("The server ended the connection") }
        failures = 0
        end()
        onEvent?(.link(.moving))
        onEvent?(.connection(up: false))
        guard isWanted, wire == nil else { return }
        open()
        let mine = turn
        clock.at(clock.nowMs + Self.movingMs) { [weak self] in
            guard let self, turn == mine, limits == nil else { return }
            onEvent?(.link(.connecting))
        }
    }

    /// Only a place that was given to somebody else is there again as soon as the person wants it.
    public func need(_ need: Need) {
        guard need != .nothing, pause?.why == .madeRoom else { return }
        pause = nil
        if isWanted, wire == nil { connect() }
    }

    private func askAgain(at ms: UInt64) {
        let mine = turn
        clock.at(ms) { [weak self] in
            guard let self, turn == mine, isWanted, wire == nil else { return }
            open()
        }
    }

    public func disconnect() {
        rest()
        owed = []
    }

    /// The core told its facts to this connection, and does not say them again.
    public func rest() {
        isWanted = false
        forgetHold()
        keepFacts(from: arrivedBefore)
        end()
    }

    private func open() {
        end()
        count()
        if let spent = patience?.spent { patience?.atOpen = spent }
        let mine = turn
        let wire = makeWire()
        self.wire = wire
        wire.onEvent = { [weak self] event in
            guard let self, turn == mine else { return }
            receive(event)
        }
        wire.open(picturesAfter: lastPicture)
    }

    /// Ends the connection, and forgets all that waited for it.
    private func end() {
        // The core counts these as told long ago, so nobody else would say them again.
        keepFacts(from: arrivedBefore) { $0.repeats > 0 }
        turn += 1
        round += 1
        wire?.onEvent = nil
        wire?.close()
        // Not before it has ended, because until then another one may leave.
        if let wire { lastPicture = max(lastPicture, wire.lastPicture, named) }
        wire = nil
        limits = nil
        isHeld = false
        numbers = PictureNumbers(after: lastPicture)
        (waiting, encoding, note, names) = (nil, nil, nil, nil)
        (basis, shown, pictureLimit) = (nil, nil, nil)
        (detailLimit, detailGivenAt) = (nil, nil)
        detailRound += 1
        sound = []
        isEnding = false
        (pictureFrom, serverFrom, holdUntil, nextLook, newest) = (0, 0, 0, nil, 0)
    }

    private func opened(_ limits: WireLimits) {
        self.limits = limits
        (pause, patience) = (nil, nil)
        openedAt = clock.nowMs
        onEvent?(.link(.connected))
        onEvent?(.connection(up: true))
    }

    /// The app ends the connection itself, and tries again after a while.
    private func giveUp(_ why: String) {
        keepFacts(from: arrivedBefore)
        lost(why)
    }

    /// Before the app ends a connection itself. After any other end, the core's hello and `waiting` say all there is.
    private func keepFacts(from doubt: UInt64, where counts: (Fact) -> Bool = { _ in true }) {
        // Those that wait already are newer: the connection had ended when they came. An old `clear_memory` must not come
        // again, or the server forgets what it learned since.
        owed = (told.filter { $0.at >= doubt && $0.repeats < Self.mostRepeats && counts($0) } + owed).suffix(Self.mostFacts)
        told = []
    }

    private func owe(_ fact: Fact) { owed = (owed + [fact]).suffix(Self.mostFacts) }

    /// What the client library got before may be taken as arrived. Behind something that is stuck nothing gets through, even if
    /// the server goes on sending, so it counts from there.
    private var arrivedBefore: UInt64 {
        Self.arrived(before: [
            wire?.hasPicture == true ? pictureGivenAt : nil, wire?.hasSound == true ? soundGivenAt : nil, clock.nowMs,
        ])
    }
    private static func arrived(before stuck: [UInt64?]) -> UInt64 {
        let sure = stuck.compactMap(\.self).min() ?? 0
        return sure > doubtMs ? sure - doubtMs : 0
    }

    private func lost(_ why: String) {
        stopCounting()
        forgetHold()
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
        forgetHold()
        let wasUp = limits != nil
        end()
        isWanted = false
        onEvent?(.link(.refused(why)))
        if wasUp { onEvent?(.connection(up: false)) }
    }

    /// The only way to stop something that is on its way. The next connection is made at once.
    private func cut(from doubt: UInt64) {
        keepFacts(from: doubt)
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
        case .starting: held()
        case .opened(let limits): opened(limits)
        case .lost(let why): lost(why)
        case .ended(let why): giveUp(why)
        case .moved: moved()
        case .waiting(let why, let seconds): mustWait(why, seconds)
        case .refused(let why): refused(why)
        case .speech(let state, let text, let sentence): onEvent?(.speech(state, text: text, sentence: sentence))
        case .sentenceOver(let sentence, let isCut): onEvent?(.sentenceOver(sentence, isCut: isCut))
        case .needsWhole: showAgain()
        case .message("maximus.ready", let message):
            pictureLimit = PictureSize(message["picture"])
            detailLimit = Self.detailLimit(message["detail"])
            onEvent?(.ready(message))
        case .message("maximus.look", let message): onEvent?(.look(message))
        case .message("maximus.speed", let message): onEvent?(.speed(message))
        case .message("maximus.voice", let message): if let works = message["voice"]?.bool { onEvent?(.voice(works)) }
        case .message("maximus.task", let message): onEvent?(.task(message))
        case .message("maximus.say", let message): onEvent?(.say(message))
        case .message("maximus.seen", let message):
            guard countDropped() else { return }
            onEvent?(.seen(message.changing("frame") { confirmed($0) }))
        case .message("maximus.action", let message):
            guard countDropped() else { return }
            onEvent?(.action(message.changing("frame") { numbers.own(for: $0) }))
        // From a newer server. The contract asks to ignore it.
        case .message: break
        }
    }

    /// The app's number of the newest picture that the server has seen. If it has the last one that left and nothing waits, it
    /// is not behind, even if a newer one was dropped here.
    private func confirmed(_ number: Int) -> Int {
        let own = numbers.own(for: number)
        return own > 0 && number == numbers.last && waiting == nil && encoding == nil ? max(own, newest) : own
    }

    // MARK: To the server

    public func send(track: String, payload: JSONValue) { send(track, payload, repeats: 0) }

    private func send(_ track: String, _ payload: JSONValue, repeats: Int) {
        epoch = max(epoch, payload["epoch"]?.int ?? 0)
        _ = countDropped()
        let isFact = Fact.isOne(track, payload)
        // The core has not heard yet that the connection is gone, or it would keep this itself.
        guard limits != nil else {
            if isFact, isWanted { owe(Fact(track: track, payload: payload, at: clock.nowMs, repeats: repeats)) }
            return
        }
        if isFact { told.append(Fact(track: track, payload: payload, at: clock.nowMs, repeats: repeats)) }
        if told.count > 2 * Self.mostFacts { told = told.suffix(Self.mostFacts) }
        switch track {
        case "maximus.hello":
            hand(track, payload)
            let late = owed
            owed = []
            late.forEach { send($0.track, $0.payload, repeats: $0.repeats + 1) }
        // The picture may be replaced before it leaves, and gets its number only then.
        case "maximus.screen": note = payload
        case "maximus.result":
            hand(track, payload.changing("frame") {
                let number = numbers.server(for: $0)
                named = max(named, number)
                return number
            })
            if ["done", "failed", "unknown"].contains(payload["status"]?.string) { holdOldPicture(upTo: payload["frame"]?.int) }
        case "maximus.names":
            names = payload
            look()
        default: hand(track, payload)
        }
    }

    /// The names of the controls belong to one picture. They wait until it has left, because one that is taken back leaves its
    /// number to the next one. If it never leaves, neither do they.
    private func giveNames() {
        guard let payload = names, let own = payload["frame"]?.int, let wire, limits != nil else { return }
        if let number = numbers.exact(for: own) {
            guard wire.lastPicture >= number else { return }
            names = nil
            // They only help, so nothing is said and no connection ends because of them.
            try? wire.send(track: "maximus.names", payload.changing("frame") { _ in number })
        } else if waiting?.frame.number != own, encoding?.frame.number != own {
            names = nil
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
            // Perhaps the app's own side ended it.
            giveUp("The connection was lost")
        }
    }

    /// The server takes the next picture as proof of what the step did, and one that was taken before the step ended is none.
    /// It may only go once it is clear that no newer one comes, because then it still shows the screen as it is.
    ///
    /// - Parameter last: the last one that was taken before the step ended. Without it, all are.
    private func holdOldPicture(upTo last: Int?) {
        let isOld = { (picture: Waiting) in last.map { picture.frame.number <= $0 } ?? true }
        if let encoding, isOld(encoding) {
            if waiting == nil { waiting = encoding }
            self.encoding = nil
            round += 1
        }
        if let waiting, isOld(waiting) { holdUntil = clock.nowMs + Self.settleMs }
        look()
    }

    public func send(_ frame: CapturedFrame) {
        defer { note = nil }
        guard limits != nil else { return }
        let now = clock.nowMs
        newest = frame.number
        if frame.isFull || frame.display != display { wholeFrom = frame.number }
        display = frame.display
        shown = nil
        waiting = Waiting(frame: frame, takenAt: min(frame.takenAt ?? now, now), note: note)
        holdUntil = frame.isLate ? now + Self.settleMs : 0
        look()
    }

    // MARK: A sharp view

    /// From `detail` in `maximus.ready`. Anything but a size that makes sense means that the server takes none.
    private static func detailLimit(_ said: JSONValue?) -> Int? {
        guard let bytes = said?["bytes"]?.number, bytes.isFinite, bytes >= Double(detailBytes.lowerBound) else { return nil }
        return Int(min(bytes, Double(min(detailBytes.upperBound, mostDetailParts * detailPiece))))
    }

    public func send(_ detail: CapturedDetail) {
        guard limits != nil, let most = detailLimit else { return }
        detailRound += 1
        let (mine, connection) = (detailRound, round)
        encoder.encode(detail.image, PictureOrder(maxBytes: most)) { [weak self] made in
            // Nobody is told if it could not be made: it only helps.
            guard let self, detailRound == mine, round == connection, case .still(let data)? = made?.content else { return }
            give(detail, data)
        }
    }

    private func give(_ detail: CapturedDetail, _ data: Data) {
        guard let wire, limits != nil, !data.isEmpty else { return }
        details += 1
        let starts = Array(stride(from: 0, to: data.count, by: Self.detailPiece))
        for (index, start) in starts.enumerated() {
            let piece = data.subdata(in: data.startIndex + start..<data.startIndex + min(start + Self.detailPiece, data.count))
            let message = Self.part(index, of: starts.count, piece, number: details, epoch: epoch)
                .merging(index == 0 ? about(detail) : [:]) { $1 }
            // The server drops a view that lacks a part.
            guard (try? wire.send(track: "maximus.detail", .object(message))) != nil else { return }
        }
        detailGivenAt = clock.nowMs
    }

    private static func part(_ index: Int, of count: Int, _ piece: Data, number: Int, epoch: Int) -> [String: JSONValue] {
        [
            "v": 1, "epoch": .number(Double(epoch)), "detail": .number(Double(number)), "part": .number(Double(index)),
            "of": .number(Double(count)), "data": .string(piece.base64EncodedString()),
        ]
    }

    /// What the first part says about the view.
    private func about(_ detail: CapturedDetail) -> [String: JSONValue] {
        let part = detail.part
        var about: [String: JSONValue] = [
            "frame": .number(Double(numbers.server(for: detail.frame))), "display": .number(Double(detail.display)),
            "x": .number(part.x.rounded()), "y": .number(part.y.rounded()), "w": .number(part.width.rounded()),
            "h": .number(part.height.rounded()), "width": .number(Double(detail.image.width)), "height": .number(Double(detail.image.height)),
        ]
        about["look"] = detail.look.map(JSONValue.string)
        return about
    }

    // MARK: Pictures

    /// One picture from before would take the place of the one that shows what happened, so it waits a moment for that one.
    public func fresh(from ms: UInt64) {
        let now = clock.nowMs
        fresh = (min(ms, now), now + Self.freshMs)
        guard limits != nil else { return }
        if let waiting, waiting.takenAt < min(ms, now) { holdUntil = max(holdUntil, now + Self.settleMs) }
        look()
    }

    /// Whether this picture is the one that was wished for.
    private func isFresh(_ picture: Waiting) -> Bool {
        guard let fresh, clock.nowMs <= fresh.until else { return false }
        return picture.takenAt >= fresh.from
    }

    /// The newest picture waits and is never lost, so that the server gets the screen as it is once nothing changes any more.
    public func pace(_ rate: Int?) { paceMs = rate.map { Self.wait(for: max(1, $0)) } ?? 0 }

    private static func wait(for rate: Int) -> UInt64 { UInt64((1000 / Double(rate)).rounded(.up)) }

    public func send(samples: [Float]) {
        guard limits != nil else { return }
        if sound.isEmpty { soundRoom = Self.mostSound }
        if samples.count > Self.atOnce { soundRoom += samples.count }
        sound += samples
        look()
        // Leaving out a part could turn "do not delete it" into "delete it". A lost connection is noticed.
        if sound.count > soundRoom { giveUp("The connection is too slow") }
    }

    public func drop(_ why: Dropping) {
        (waiting, encoding, note, names) = (nil, nil, nil, nil)
        (basis, shown) = (nil, nil)
        round += 1
        guard let wire, limits != nil else { return }
        // Asked first, because what is taken back does not wait any more.
        let doubt = arrivedBefore
        let detailWaits = detailGivenAt.map { clock.nowMs < $0 + Self.detailLeaveMs } ?? false
        let soundWaits = wire.hasSound || !sound.isEmpty
        let patience = why == .requestOver ? Self.leaveMs : Self.clogMs
        let isPictureStuck = wire.hasPicture && clock.nowMs >= pictureGivenAt + patience
        let isSoundStuck = wire.hasSound && clock.nowMs >= soundGivenAt + patience
        let isPictureLeaving = wire.takeBackPicture()
        numbers.takeBack(after: wire.lastPicture)
        // The next picture would get a number that the server does not take for a new one. Another connection can leave it out.
        let isNumberSpent = named > numbers.last
        switch why {
        case .requestOver:
            if isPictureLeaving {
                cutIfStuck(picture: true, sound: false)
            } else if isPictureStuck || isNumberSpent {
                cut(from: doubt)
            }
        case .appHidden: if isPictureLeaving || isPictureStuck || isNumberSpent || detailWaits { cut(from: doubt) }
        case .password, .away, .stopped:
            sound = []
            let isSoundLeaving = wire.takeBackSound()
            // After `stop` it makes no difference what the server did not hear. Otherwise it has to notice the hole.
            let isHole = why != .stopped && soundWaits
            // Sound that waits behind sound means that nothing gets through.
            let isStuck = isPictureLeaving || isPictureStuck || isSoundStuck || isSoundLeaving && soundWaits
            // After `stop` a view of the screen as it was does no harm. At a password or a locked screen it must not arrive.
            if isStuck || isHole || isNumberSpent || detailWaits && why != .stopped {
                cut(from: doubt)
            } else if isSoundLeaving {
                cutIfStuck(picture: false, sound: true)
            }
        }
    }

    /// Everything takes a moment to leave, and that is no reason to end a good connection. What stays longer would go out
    /// much later, and hold up everything behind it, such as `stop`.
    private func cutIfStuck(picture: Bool, sound: Bool) {
        let mine = turn, given = (picture: numbers.last, sound: soundGivenAt)
        clock.at(clock.nowMs + Self.leaveMs) { [weak self] in
            guard let self, turn == mine, let wire else { return }
            let isPicture = picture && numbers.last == given.picture && wire.hasPicture
            // Nothing newer was handed over, so there is nothing that this could take back by mistake.
            let isSound = sound && soundGivenAt == given.sound && wire.takeBackSound()
            guard isPicture || isSound else { return }
            cut(from: min(arrivedBefore, Self.arrived(before: [isSound ? given.sound : nil, clock.nowMs])))
        }
    }

    // MARK: Handing over

    /// Hands over what can leave now, and looks again later if something has to wait.
    private func look() {
        giveSound()
        let next = givePicture()
        giveNames()
        let again = [names == nil ? nil : clock.nowMs + Self.lookMs, sound.isEmpty ? nil : clock.nowMs + Self.lookMs, next].compactMap(\.self).min()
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
        guard countDropped(), let wire, let limits, let next = waiting, encoding == nil else { return nil }
        let from = max(isFresh(next) ? serverFrom : pictureFrom, holdUntil)
        guard clock.nowMs >= from else { return from }
        guard !wire.hasPicture else { return clock.nowMs + Self.lookMs }
        waiting = nil
        encoding = next
        let mine = round
        var order = PictureOrder(maxBytes: limits.pictureBytes)
        order.limit = pictureLimit
        order.isFollowed = limits.takesAreas
        order.basis = wholeFrom == nil && !wire.needsWhole ? basis : nil
        order.focus = next.frame.focus
        encoder.encode(next.frame.image, order) { [weak self] made in
            guard let self, round == mine else { return }
            encoding = nil
            give(next, made)
            look()
        }
        return nil
    }

    /// If a picture is taken back after the server was told of its display, the next one has the same number. The server
    /// would take it for that display, and click in the wrong place.
    private func correction(_ number: Int, _ display: Int) -> JSONValue? {
        guard number == announced else { return nil }
        return ["v": 1, "epoch": .number(Double(epoch)), "frame": .number(Double(number)), "display": .number(Double(display))]
    }

    private func give(_ picture: Waiting, _ made: EncodedPicture?) {
        guard countDropped(), let wire, let limits else { return }
        guard let made else {
            onEvent?(.problem("The picture of your screen is too large for this server."))
            return
        }
        // The server can ask for a full one at any time, also while this was being made.
        if case .areas = made.content, wire.needsWhole { return giveWhole(picture) }
        let number = numbers.last + 1
        if let note = picture.note ?? correction(number, picture.frame.display) {
            hand("maximus.screen", note.changing("frame") { _ in number })
            announced = picture.note == nil ? 0 : number
        }
        guard self.wire === wire else { return }
        do {
            pictureGivenAt = clock.nowMs
            guard try wire.send(picture: made.content, takenAt: picture.takenAt) else { return giveWhole(picture) }
            numbers.add(picture.frame.number)
            basis = made.basis
            if case .areas = made.content {
                shown = picture
            } else {
                shown = nil
                if let from = wholeFrom, picture.frame.number >= from { wholeFrom = nil }
            }
            serverFrom = clock.nowMs + Self.wait(for: limits.picturesPerSecond)
            pictureFrom = max(serverFrom, clock.nowMs + paceMs)
            if isFresh(picture) { fresh = nil }
            // The rest of the screen has changed as well. While nothing changes again, the system gives no new picture.
            if made.isPartial, waiting == nil { waiting = picture }
        } catch {
            // It is closing. The event that says so follows.
        }
    }

    /// The client library drops areas that wait when the server cannot use them. They never got a number, and the next
    /// picture gets it.
    ///
    /// - Returns: false if the connection had to end for it.
    private func countDropped() -> Bool {
        guard limits != nil, let wire, !wire.hasPicture, numbers.last > wire.lastPicture else { return true }
        numbers.takeBack(after: wire.lastPicture)
        basis = nil
        // The server does not take a picture with this number for a new one. Another connection can leave it out.
        guard named > numbers.last else { return true }
        cut(from: arrivedBefore)
        return false
    }

    /// The server cannot use the areas that it got last. While nothing changes the system gives no picture, so the last one goes
    /// again, in full. A newer one is better, and may be about to come.
    private func showAgain() {
        guard countDropped() else { return }
        basis = nil
        guard let last = shown, waiting == nil, encoding == nil else { return }
        shown = nil
        waiting = last
        holdUntil = clock.nowMs + Self.settleMs
        look()
    }

    /// The areas of this picture are of no use to the server. It goes as a full one, unless a newer one waits already.
    private func giveWhole(_ picture: Waiting) {
        basis = nil
        if waiting == nil { waiting = picture }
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

extension PictureSize {
    /// What a server may ask for. Anything smaller cannot be read, and anything else is no size.
    static let sides = 320...16_384

    /// From `maximus.ready`. Without a size that makes sense, there is no limit.
    init?(_ message: JSONValue?) {
        guard let width = message?["width"]?.int, let height = message?["height"]?.int, Self.sides.contains(width),
            Self.sides.contains(height)
        else { return nil }
        self.init(width: width, height: height)
    }
}
