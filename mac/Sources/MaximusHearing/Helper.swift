import Foundation

/// Keeps the recogniser running beside the app, and starts it again if it ends.
@MainActor final class Helper {
    /// Where it can be reached. The key keeps every other program on this Mac out.
    struct Door: Sendable, Equatable {
        let port: UInt16
        let key: String
        func url(_ scheme: String, _ path: String) -> URL { URL(string: "\(scheme)://127.0.0.1:\(port)\(path)")! }
    }

    struct Timing: Sendable {
        /// To load the model. That took less than 1 s on an M2 Pro, and 16 s the very first time.
        var start = Duration.seconds(60)
        /// One that ends sooner may do so again. So each start after that waits longer.
        var lived = Duration.seconds(10)
        var pauses: [Duration] = [.milliseconds(500), .seconds(1), .seconds(2), .seconds(5), .seconds(15), .seconds(30)]
    }

    private(set) var door: Door?
    /// The files are not the published ones, so nothing was started.
    var onNotGenuine: (() -> Void)?
    private let command: @Sendable (UInt16) -> [String]
    private let isGenuine: @Sendable () -> Bool
    private let timing: Timing
    private let web: URLSession
    private var keeping: Task<Void, Never>?
    private var child: ChildProgram?

    init(command: @escaping @Sendable (UInt16) -> [String], isGenuine: @escaping @Sendable () -> Bool, timing: Timing = Timing(), web: URLSession) {
        (self.command, self.isGenuine, self.timing, self.web) = (command, isGenuine, timing, web)
    }

    func start() {
        guard keeping == nil else { return }
        keeping = Task { [weak self] in
            var short = 0
            while !Task.isCancelled {
                let began = ContinuousClock.now
                guard let timing = self?.timing, await self?.live() == true, !Task.isCancelled else { break }
                short = began.duration(to: .now) < timing.lived ? short + 1 : 0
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

    /// One life of the program. False if it cannot be started at all.
    private func live() async -> Bool {
        let isGenuine = isGenuine
        guard await Task.detached(operation: { isGenuine() }).value else {
            if !Task.isCancelled { onNotGenuine?() }
            return false
        }
        guard !Task.isCancelled, let port = ChildProgram.freePort() else { return false }
        let door = Door(port: port, key: (0..<4).map { _ in String(UInt64.random(in: .min ... .max), radix: 36) }.joined())
        var environment = ProcessInfo.processInfo.environment.filter { ["HOME", "LANG", "PATH", "TMPDIR", "USER"].contains($0.key) }
        environment["NEMO_SPEECH_HTTP_API_KEY"] = door.key
        guard let child = ChildProgram(command(port), environment: environment) else { return false }
        self.child = child
        let waiting = Task { await opens(door, child) }
        let ended = Task {
            await child.end.value
            waiting.cancel()
        }
        let isOpen = await waiting.value
        if isOpen, !Task.isCancelled { self.door = door } else { child.close() }
        await ended.value
        if self.child === child { (self.child, self.door) = (nil, nil) }
        return true
    }

    private func opens(_ door: Door, _ child: ChildProgram) async -> Bool {
        let latest = ContinuousClock.now + timing.start
        while !Task.isCancelled, ContinuousClock.now < latest {
            let answer = try? await web.data(from: door.url("http", "/health")).1 as? HTTPURLResponse
            if answer?.statusCode == 200 { return child.listens(on: door.port) }
            try? await Task.sleep(for: .milliseconds(50))
        }
        return false
    }
}
