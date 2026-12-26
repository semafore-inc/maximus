import Foundation
import MaximusKit
import MaximusLink
import os

/// The way into each session of the person's own app: it asks the platform itself for a grant, with the key from the Keychain.
/// For one person. As soon as others use the same app, the sign-in service takes this place, see ``HostedEntry``.
public final class AppEntry: ServerEntry {
    private struct Memory {
        /// Which key this is about. What belongs to an earlier one does not count any more, however late it comes.
        var turn = 0
        var pace = Pace()
    }
    private struct Grant: Decodable { let token: String }
    private struct Envelope<Value: Decodable>: Decodable { let ok: Bool, data: Value? }
    private struct Nothing: Decodable {}

    /// Maximus goes on with a new session then. Without the key there is none.
    static let longest = 3600

    private let keys: any AppKeyKeeping
    private let carrier: any Carrying
    private let waiting: HostedEntry.Waiting
    private let now: @Sendable () -> Date
    private let onAnswer: @Sendable (Int, AppProblem?) -> Void
    private let memory = OSAllocatedUnfairLock(initialState: Memory())

    /// - Parameter onAnswer: hears for which ``turn`` an attempt was, and how it went: nothing if it went well.
    init(
        keys: any AppKeyKeeping, carrier: any Carrying, waiting: HostedEntry.Waiting = .init(), now: @escaping @Sendable () -> Date = { .now },
        onAnswer: @escaping @Sendable (Int, AppProblem?) -> Void = { _, _ in }
    ) {
        (self.keys, self.carrier, self.waiting, self.now, self.onAnswer) = (keys, carrier, waiting, now, onAnswer)
    }

    /// Which key counts now.
    var turn: Int { memory.withLock { $0.turn } }
    /// With another key, the past does not count.
    func startAnew() { memory.withLock { $0 = Memory(turn: $0.turn + 1) } }

    public var obstacle: String? {
        do { return try keys.about() == nil ? AppProblem.noKey.words : nil } catch { return nil }
    }
    public func rested() { memory.withLock { $0.pace.rest() } }
    /// Each minute counts at the platform, and nobody else looks after the app.
    public var hasLimit: Bool { true }
    public func hadToWait() { memory.withLock { $0.pace.wait() } }
    /// The person runs the app themselves, so only they can put it right.
    private func cannotStart(code: String?, _ turn: Int) -> WireEvent {
        let problem: AppProblem = switch code {
        case "app_paused": .paused
        case "app_suspended": .suspended
        default: .startFailed
        }
        tell(turn, problem)
        return problem.event
    }
    public func turnedAway(status: Int) -> WireEvent { .lost("Semafore did not let Maximus in") }

    private func note(_ turn: Int, _ change: @Sendable (inout Memory) -> Void) {
        memory.withLock { if $0.turn == turn { change(&$0) } }
    }
    private func tell(_ turn: Int, _ problem: AppProblem?) {
        if memory.withLock({ $0.turn == turn }) { onAnswer(turn, problem) }
    }

    public func enter() async throws -> Entrance {
        let turn = turn
        do {
            let access = try await access(turn)
            tell(turn, nil)
            return Entrance(access: access, cannotStart: { self.cannotStart(code: $0, turn) }) { _ in
                let now = self.waiting.now()
                self.note(turn) { $0.pace.open(at: now) }
            }
        } catch let problem as AppProblem {
            if problem == .tooFast { note(turn) { $0.pace.slowDown() } }
            tell(turn, problem)
            throw EntryProblem(problem.event)
        }
    }

    private func access(_ turn: Int) async throws -> ServerAccess {
        let found: AppKey?
        do { found = try keys.key() } catch { throw AppProblem.noKeychain }
        guard let key = found else { throw AppProblem.noKey }
        try await takeTime(turn)
        guard self.turn == turn else { throw CancellationError() }  // there is another key by now
        let token = try await grant(key)
        note(turn) { $0.pace.grant() }
        guard let place = key.about.place else { throw AppProblem.mistake }
        return ServerAccess(place: place, token: token)
    }

    /// Longer after each failure, and not for ever.
    private func takeTime(_ turn: Int) async throws {
        let (now, spread) = (waiting.now(), waiting.spread())
        let (due, isOver) = memory.withLock { ($0.pace.next(at: now, spread: spread), $0.pace.isOver()) }
        if isOver { throw AppProblem.neverStays }
        if due > now { try await waiting.sleep(due - now) }
        try Task.checkCancellation()
        let asked = waiting.now()
        note(turn) { $0.pace.ask(at: asked) }
    }

    private func grant(_ key: AppKey) async throws -> ServerToken {
        guard let url = key.about.grants else { throw AppProblem.mistake }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Bearer \(key.token.reveal())", forHTTPHeaderField: "Authorization")
        request.httpBody = Data(#"{"max_duration_s":\#(Self.longest)}"#.utf8)
        let answer: Carried
        do { answer = try await carrier.carry(request) } catch {
            try Task.checkCancellation()
            throw AppProblem.noAnswer
        }
        return try read(answer, key)
    }

    /// Something between here and the platform may answer in its place, with a page in place of data.
    private func read(_ answer: Carried, _ key: AppKey) throws(AppProblem) -> ServerToken {
        if (300..<400).contains(answer.status) { throw .elsewhere }
        guard let kind = try? JSONDecoder().decode(Envelope<Nothing>.self, from: answer.body) else { throw .tryAgain }
        switch answer.status {
        case 200..<300 where kind.ok:
            guard let grant = try? JSONDecoder().decode(Envelope<Grant>.self, from: answer.body).data, let token = try? ServerToken(grant.token)
            else { throw .mistake }
            return token
        case 401: throw key.about.ends <= now() ? .keyOver : .keyRefused
        case 403: throw .notAllowed
        case 404, 409: throw .noApp
        case 429: throw .tooFast
        case 500...: throw .tryAgain
        default: throw .mistake
        }
    }
}
