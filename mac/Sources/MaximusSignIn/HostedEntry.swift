import Foundation
import MaximusLink
import os

/// Gets a new grant for each connection to the hosted server. A grant is only ever in memory, and only until it is used.
public final class HostedEntry: ServerEntry {
    /// Time, as far as the waits need it.
    struct Waiting: Sendable {
        var now: @Sendable () -> ContinuousClock.Instant = { .now }
        var sleep: @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
        var spread: @Sendable () -> Double = { .random(in: 1...1.2) }
    }
    private struct Memory {
        /// Which sign-in this is about. What belongs to an earlier one does not count any more, however late it comes.
        var turn = 0
        var pace = Pace()
        /// Why the last session could not be made known. Another one would end the same way.
        var stuck: ServiceProblem?
        /// Goes up with each session, and when it was ended on purpose.
        var session = 0
    }

    /// The service ends a session that nobody has named within half a minute.
    static let claimWaits: [Duration] = [.zero, .seconds(2), .seconds(4), .seconds(8)]

    private let client: ServiceClient
    private let keys: any KeyKeeping
    private let waiting: Waiting
    private let onProblem: @Sendable (ServiceProblem) -> Void
    private let memory = OSAllocatedUnfairLock(initialState: Memory())
    private let log = Logger(subsystem: "inc.semafore.maximus", category: "sign-in")

    init(
        client: ServiceClient, keys: any KeyKeeping, waiting: Waiting = Waiting(),
        onProblem: @escaping @Sendable (ServiceProblem) -> Void = { _ in }
    ) {
        (self.client, self.keys, self.waiting, self.onProblem) = (client, keys, waiting, onProblem)
    }

    /// After signing in or out, the past does not count.
    func startAnew() { memory.withLock { $0 = Memory(turn: $0.turn + 1) } }

    public var obstacle: String? { (try? keys.hasKey()) == false ? ServiceProblem.signInAgain.words : nil }

    public func rested() {
        memory.withLock {
            $0.pace.rest()
            $0.session += 1
        }
    }

    private func note(_ turn: Int, _ change: @Sendable (inout Memory) -> Void) {
        memory.withLock { if $0.turn == turn { change(&$0) } }
    }

    public func enter() async throws -> Entrance {
        let turn = memory.withLock { $0.turn }
        do {
            return try await grant(turn)
        } catch let problem as ServiceProblem {
            if case .waiting = problem {
                note(turn) { $0.pace.wait() }
                throw EntryProblem(problem.event)
            }
            if problem == .tooFast { note(turn) { $0.pace.slowDown() } }
            if memory.withLock({ $0.turn == turn }) { onProblem(problem) }
            throw EntryProblem(problem.event)
        }
    }

    private func grant(_ turn: Int) async throws -> Entrance {
        let stuck = memory.withLock { memory in
            defer { memory.stuck = nil }
            return memory.stuck
        }
        if let stuck { throw stuck }
        let found: (any DeviceKey)?
        do { found = try keys.key() } catch { throw ServiceProblem.noKey }
        guard let key = found else { throw ServiceProblem.signInAgain }
        let (now, spread) = (waiting.now(), waiting.spread())
        let (due, isOver) = memory.withLock { ($0.pace.next(at: now, spread: spread), $0.pace.isOver()) }
        if isOver { throw ServiceProblem.neverStays }
        if due > now { try await waiting.sleep(due - now) }
        try Task.checkCancellation()
        let asked = waiting.now()
        let session = memory.withLock { memory in
            guard memory.turn == turn else { return 0 }
            memory.pace.ask(at: asked)
            memory.session += 1
            return memory.session
        }
        let connect = try await client.connect(key)
        note(turn) { $0.pace.grant() }
        guard let place = try? ServerPlace(connect.url), !place.isThisComputer || client.service.isThisComputer else { throw ServiceProblem.mistake("bad_address") }
        return Entrance(access: ServerAccess(place: place, token: connect.grant)) { name in
            await self.opened(name, known: connect.session != nil, key, turn, session)
        }
    }

    private func opened(_ name: String?, known: Bool, _ key: any DeviceKey, _ turn: Int, _ session: Int) async {
        let now = waiting.now()
        note(turn) { $0.pace.open(at: now) }
        guard !known else { return }
        do {
            guard let name, (16...128).contains(name.utf8.count), name.utf8.allSatisfy(ServiceClient.isNameByte) else {
                throw ServiceProblem.mistake("no_session_name")
            }
            try await claim(name, key)
        } catch let problem as ServiceProblem {
            log.error("the session could not be made known: \(problem.words, privacy: .public)")
            // For the moment is for the moment. The next connection has its own chance, after its own wait.
            if case .refused = problem.event { note(turn) { if $0.session == session { $0.stuck = problem } } }
        } catch {}
    }

    private func claim(_ name: String, _ key: any DeviceKey) async throws {
        var last = ServiceProblem.noAnswer
        for wait in Self.claimWaits {
            if wait > .zero { try await waiting.sleep(wait) }
            do { return try await client.claim(session: name, key) } catch let problem as ServiceProblem {
                guard case .lost = problem.event else { throw problem }
                last = problem
            }
        }
        throw last
    }

    public func hadToWait() { memory.withLock { $0.pace.wait() } }

    public func turnedAway(status: Int) -> WireEvent { .lost("The server did not let Maximus in") }
}
