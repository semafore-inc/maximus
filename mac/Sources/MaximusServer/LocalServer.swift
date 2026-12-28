import Foundation
import MaximusChild
import MaximusKit
import MaximusLink
import Observation
import os

/// Keeps the server in this app running: starts it, starts it again when it ends, and ends it with the app, even if the app crashes.
///
/// It listens on 127.0.0.1 only, on a free port that is another one each time, and lets in only who has the token of this one start. So
/// it does not matter what else listens on this Mac, such as a server that somebody started by hand.
@MainActor @Observable public final class LocalServer: LocalServing {
    struct Timing: Sendable {
        /// Until it answers. The very first start is slow, because macOS looks at every file that it loads. It also asks the model service
        /// about the key first.
        var start = Duration.seconds(90)
        var look = Duration.milliseconds(50)
        /// One that ends sooner than this has failed.
        var lived = Duration.seconds(30)
        var pauses: [Duration] = [.milliseconds(500), .seconds(1), .seconds(2), .seconds(5), .seconds(15), .seconds(30), .seconds(60)]
    }

    /// Where it can be reached. Each start has a new one.
    struct Door: Sendable, Equatable {
        let port: UInt16
        let token: String
        var access: ServerAccess? {
            guard let place = try? ServerPlace("ws://127.0.0.1:\(port)"), let token = try? ServerToken(token) else { return nil }
            return ServerAccess(place: place, token: token)
        }
    }

    public private(set) var state = LocalState.off
    /// Goes up when a key is saved or removed, so that whoever shows it looks again.
    private var keyChanges = 0
    @ObservationIgnored private(set) var door: Door?
    @ObservationIgnored private let files: ServerFiles?
    @ObservationIgnored private let places: ServerPlaces
    @ObservationIgnored private let keys: any ModelKeyKeeping
    @ObservationIgnored private let timing: Timing
    @ObservationIgnored private let change: @Sendable (ServerOrder) -> ServerOrder
    @ObservationIgnored private var wish: LocalWish?
    @ObservationIgnored private var child: ChildProgram?
    @ObservationIgnored private var keeping: Task<Void, Never>?
    @ObservationIgnored private var hasLog = false
    @ObservationIgnored private let log = Logger(subsystem: "inc.semafore.maximus", category: "server")
    /// Asks only this Mac, and never a proxy.
    @ObservationIgnored private let web: URLSession = {
        let settings = URLSessionConfiguration.ephemeral
        settings.connectionProxyDictionary = [:]
        settings.timeoutIntervalForRequest = 5
        return URLSession(configuration: settings)
    }()

    public convenience init() { self.init(files: .inside(Bundle.main.resourceURL), places: .usual, keys: KeychainModelKeys()) }

    /// - Parameter change: lets a test have another model service asked.
    init(
        files: ServerFiles?, places: ServerPlaces, keys: any ModelKeyKeeping, timing: Timing = Timing(),
        change: @escaping @Sendable (ServerOrder) -> ServerOrder = { $0 }
    ) {
        (self.files, self.places, self.keys, self.timing, self.change) = (files, places, keys, timing, change)
    }

    // MARK: What the app asks for

    public var entry: any ServerEntry { LocalEntry(server: self) }

    public func run(_ wish: LocalWish?) {
        // One that waits for the person, or has failed, looks again.
        if wish == self.wish, keeping != nil || wish == nil { return }
        self.wish = wish
        startAnew()
    }

    public func hasKey(for model: ModelChoice) -> Bool {
        _ = keyChanges
        return keys.has(for: model.keyOwner)
    }

    public func save(_ key: ModelKey?, for model: ModelChoice) throws {
        try keys.save(key, for: model.keyOwner)
        keyChanges += 1
        if let wish, wish.model.keyOwner == model.keyOwner { startAnew() }
    }

    // MARK: Running it

    private func startAnew() {
        let before = child
        keeping?.cancel()
        before?.close()
        (keeping, child, door) = (nil, nil, nil)
        guard let wish else { return state = .off }
        guard let files else { return state = .failed(LocalState.noServerWords) }
        let key: ModelKey?
        do { key = try keys.key(for: wish.model.keyOwner) } catch {
            return state = .failed("Your Keychain did not give Maximus the key for the model. Open Maximus again and allow it, or paste the key again.")
        }
        guard key != nil || !wish.model.isHosted else { return state = .needsKey }
        state = .starting
        keeping = Task { [weak self] in
            // Two of them would write the same file about what was spent.
            await before?.end.value
            await self?.keep(wish, files, key)
        }
    }

    private func keep(_ wish: LocalWish, _ files: ServerFiles, _ key: ModelKey?) async {
        do {
            if !hasLog { try places.startLog() } else { try places.prepare() }
            hasLog = true
        } catch {
            return fail("Maximus could not write its files in your Library folder. Is the disk full?")
        }
        var short = 0
        while !Task.isCancelled {
            let start = places.logSize
            let lived = await live(wish, files, key)
            guard !Task.isCancelled else { return }
            if let why = places.complaint(after: start) {
                log.error("the server did not start")
                return fail(why)
            }
            short = lived < timing.lived ? short + 1 : 1
            state = .startsAgain
            log.notice("the server ended by itself, \(short) times in a row")
            try? await Task.sleep(for: timing.pauses[min(short, timing.pauses.count) - 1])
        }
    }

    private func fail(_ why: String) {
        guard !Task.isCancelled else { return }
        state = .failed(why)
        keeping = nil
    }

    /// One life of the server, and how long it could be used.
    private func live(_ wish: LocalWish, _ files: ServerFiles, _ key: ModelKey?) async -> Duration {
        guard let port = ChildProgram.freePort() else { return .zero }
        let door = Door(port: port, token: (0..<4).map { _ in String(UInt64.random(in: .min ... .max), radix: 16) }.joined(separator: "-"))
        let order = change(
            ServerOrder(wish, files: files, places: places, port: port, inherited: ProcessInfo.processInfo.environment))
        guard let child = ChildProgram(order.command, environment: order.environment, secrets: [door.token, key?.reveal() ?? ""], log: places.log) else { return .zero }
        self.child = child
        let answers = Task { await self.answers(door, child) }
        let watching = Task {
            await child.end.value
            answers.cancel()
        }
        let isUp = await answers.value
        let up = ContinuousClock.now
        if isUp, !Task.isCancelled, self.child === child {
            (self.door, state) = (door, .running)
            log.notice("the server runs")
        } else {
            child.close()
        }
        await watching.value
        if self.child === child { (self.child, self.door) = (nil, nil) }
        return isUp ? up.duration(to: .now) : .zero
    }

    /// Where it can be reached now. Nothing if the program there is not ours, as when another one took the port right after a crash.
    var openDoor: Door? {
        guard let door, child?.listener(on: door.port) != nil else { return nil }
        return door
    }

    /// Whether our own program answers at the port. Another one could have taken it first.
    private func answers(_ door: Door, _ child: ChildProgram) async -> Bool {
        let latest = ContinuousClock.now + timing.start
        while !Task.isCancelled, ContinuousClock.now < latest {
            if child.listener(on: door.port) != nil {
                let answer = try? await web.data(from: URL(string: "http://127.0.0.1:\(door.port)/health")!).1 as? HTTPURLResponse
                if answer?.statusCode == 200 { return true }
            }
            try? await Task.sleep(for: timing.look)
        }
        return false
    }
}

/// Waits for the server in this app, and says what is wrong if it does not come.
struct LocalEntry: ServerEntry {
    /// After that, the bar says why there is no connection, and the app goes on trying.
    static let patience = Duration.seconds(20)
    let server: LocalServer

    var isOnThisMac: Bool { true }

    func enter() async throws -> Entrance {
        let latest = ContinuousClock.now + Self.patience
        while true {
            try Task.checkCancellation()
            let (state, access) = await (server.state, server.openDoor?.access)
            switch state {
            case .running: if let access { return Entrance(access: access) { _ in } }
            case .needsKey, .failed: throw EntryProblem(.refused(state.words))
            case .off, .starting, .startsAgain: break
            }
            guard ContinuousClock.now < latest else { throw EntryProblem(.lost(Self.late(state))) }
            try await Task.sleep(for: .milliseconds(50))
        }
    }

    static func late(_ state: LocalState) -> String {
        state == .startsAgain ? "The server in Maximus ended by itself" : "The server in Maximus is still starting"
    }

    /// Each start has a new token, so this one was made for a server that is gone.
    func turnedAway(status: Int) -> WireEvent { .lost("The server in Maximus has just started anew") }
    func hadToWait() {}
    var obstacle: String? { nil }
    func rested() {}
}
