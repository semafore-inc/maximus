import Foundation
import MaximusChild

/// Keeps the recogniser running beside the app, and starts it again if it ends or hangs.
@MainActor final class Helper {
    /// Where it can be reached. The key keeps out the programs of other people on this Mac. Those of the same person could read it.
    struct Door: Sendable, Equatable {
        let port: UInt16
        let key: String
        func url(_ scheme: String, _ path: String) -> URL { URL(string: "\(scheme)://127.0.0.1:\(port)\(path)")! }
    }

    struct Timing: Sendable {
        /// To load the model. That took less than 1 s on an M2 Pro, and 16 s the very first time.
        var start = Duration.seconds(60)
        /// One that never answers, or ends sooner than this after its first answer, may do so again. So each start after that waits
        /// longer. A start reads 700 MB.
        var lived = Duration.seconds(10)
        var pauses: [Duration] = [.milliseconds(500), .seconds(1), .seconds(2), .seconds(5), .seconds(15), .seconds(30), .seconds(120), .seconds(600)]
        /// Before files that could not be read are read once more.
        var again = Duration.seconds(1)
    }

    /// How many sentences in a row may stay without an answer before it is started again, which takes about 1 s.
    nonisolated static let mostStuck = 2

    /// How long a program may leave a new connection waiting. One that is busy still takes it at once.
    static let taking = Duration.milliseconds(500)

    private(set) var door: Door?
    private var stuck = 0
    /// What compares the files gives this. It looks at the program that runs, by its number.
    typealias Look = @Sendable (pid_t) -> KnownFiles.Answer

    /// The files are not the published ones, so nothing was started.
    var onNotGenuine: (() -> Void)?
    /// The files could not be read, twice in a row, so nobody knows whether they are the published ones. Nothing was started.
    var onUnreadable: (() -> Void)?
    /// It can be used from now on. Comes after each start.
    var onOpen: (() -> Void)?
    /// The name under which the program looks for its key.
    private let keyName: String
    private let mostStuck: Int
    private let command: @Sendable (UInt16) -> [String]
    private let compare: @Sendable () throws -> Look?
    private let timing: Timing
    private let web: URLSession
    private var keeping: Task<Void, Never>?
    private var child: ChildProgram?

    init(
        command: @escaping @Sendable (UInt16) -> [String], compare: @escaping @Sendable () throws -> Look?, timing: Timing = Timing(), web: URLSession,
        keyName: String = "NEMO_SPEECH_HTTP_API_KEY", mostStuck: Int = Helper.mostStuck
    ) {
        (self.command, self.compare, self.timing, self.web) = (command, compare, timing, web)
        (self.keyName, self.mostStuck) = (keyName, mostStuck)
    }

    func start() {
        guard keeping == nil else { return }
        keeping = Task { [weak self] in
            var short = 0
            while !Task.isCancelled {
                guard let timing = self?.timing, let open = await self?.live(), !Task.isCancelled else { break }
                short = open < timing.lived ? short + 1 : 0
                if short > 0 { try? await Task.sleep(for: timing.pauses[min(short, timing.pauses.count) - 1]) }
            }
            // Something is missing or wrong. Only another `start` looks again.
            if !Task.isCancelled { self?.keeping = nil }
        }
    }

    func stop() {
        keeping?.cancel()
        child?.close()
        (keeping, child, door) = (nil, nil, nil)
    }

    /// Whether our own program has the other end of the connection from this port of ours. If not, somebody has joined it on its
    /// port. Then it is ended, and the next one gets another port.
    func holds(_ door: Door, from port: UInt16) -> Bool {
        guard door == self.door, let child else { return false }
        if child.holds(door.port, from: port) { return true }
        giveUp()
        return false
    }

    /// The same for a connection on which nothing was said yet. macOS opens it before the program takes it, which is a moment later.
    func holdsSoon(_ door: Door, from port: UInt16) async -> Bool {
        let latest = ContinuousClock.now + Self.taking
        while door == self.door, let child, !Task.isCancelled, ContinuousClock.now < latest {
            if child.holds(door.port, from: port) { return true }
            try? await Task.sleep(for: .milliseconds(2))
        }
        // Nobody else took it if the one who asked has gone.
        return !Task.isCancelled && holds(door, from: port)
    }

    /// The program behind this door has finished a sentence, or has left it without an answer for too long.
    func judge(_ door: Door, isStuck: Bool) {
        guard door == self.door else { return }  // that one is gone already
        stuck = isStuck ? stuck + 1 : 0
        if stuck >= mostStuck { giveUp() }
    }

    /// Ends the program that runs, and `start` goes on with the next one. One that hangs is killed after 2 s.
    private func giveUp() {
        door = nil
        child?.close()
    }

    /// One life of the program, and how long it could be used. Nil if trying again does not help.
    private func live() async -> Duration? {
        guard let look = await compared() else { return nil }
        guard !Task.isCancelled, ChildProgram.isPossible else { return nil }
        guard let port = ChildProgram.freePort() else { return .zero }
        let door = Door(port: port, key: (0..<4).map { _ in String(UInt64.random(in: .min ... .max), radix: 36) }.joined())
        var environment = ProcessInfo.processInfo.environment.filter { ["HOME", "LANG", "PATH", "TMPDIR", "USER"].contains($0.key) }
        environment[keyName] = door.key
        guard let child = ChildProgram(command(port), environment: environment) else { return .zero }
        self.child = child
        let waiting = Task { await opens(door, child, look) }
        let ended = Task {
            await child.end.value
            waiting.cancel()
        }
        let isOpen = await waiting.value
        let opened = ContinuousClock.now
        if isOpen, !Task.isCancelled {
            (self.door, stuck) = (door, 0)
            onOpen?()
        } else {
            child.close()
        }
        await ended.value
        if self.child === child { (self.child, self.door) = (nil, nil) }
        return isOpen ? opened.duration(to: .now) : .zero
    }

    /// Nil if the files are not the published ones, or if nobody can tell. Somebody was told that.
    private func compared() async -> Look? {
        let compare = compare
        func once() async -> Result<Look?, any Error> { await Task.detached { Result { try compare() } }.value }
        var found = await once()
        if case .failure = found, !Task.isCancelled {
            try? await Task.sleep(for: timing.again)
            if !Task.isCancelled { found = await once() }
        }
        guard !Task.isCancelled else { return nil }
        switch found {
        case .success(let look?): return look
        case .success(nil): onNotGenuine?()
        case .failure: onUnreadable?()
        }
        return nil
    }

    /// Files that were swapped between the comparison and the start do not count as changed for good: the next start compares all
    /// of them once more, and says so then.
    private func opens(_ door: Door, _ child: ChildProgram, _ look: @escaping Look) async -> Bool {
        let latest = ContinuousClock.now + timing.start
        while !Task.isCancelled, ContinuousClock.now < latest {
            let answer = try? await web.data(from: door.url("http", "/health")).1 as? HTTPURLResponse
            if answer?.statusCode == 200 {
                guard let pid = child.listener(on: door.port) else { return false }
                switch await Task.detached(operation: { look(pid) }).value {
                case .yes: return true
                case .no: return false
                case .notYet: break
                }
            }
            try? await Task.sleep(for: .milliseconds(50))
        }
        return false
    }
}
