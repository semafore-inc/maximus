import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import Testing

@testable import MaximusSemafore

/// The Maximus server in a process of its own. It is found through the Python that it is installed in.
final class RealServer: @unchecked Sendable {
    static let python = ProcessInfo.processInfo.environment["MAXIMUS_SERVER_PYTHON"].flatMap { $0.isEmpty ? nil : $0 }
    static let missing: Comment = "NOT TESTED against a server: set MAXIMUS_SERVER_PYTHON to the Python of an installed Maximus server"

    private let process = Process()
    private let input = Pipe(), output = Pipe()
    private let ended = DispatchSemaphore(value: 0)
    private let lock = NSLock()
    private var rest = Data()
    private var told: [JSONValue] = []

    var lines: [JSONValue] { lock.withLock { told } }
    var port: Int { lines.first?["port"]?.int ?? 0 }
    /// Only a newer server library can do that.
    var hearsLiveWords: Bool { lines.first?["live"]?.bool ?? false }
    /// Only a newer one takes what changed instead of full pictures.
    var takesAreas: Bool { lines.first?["areas"]?.bool ?? false }
    /// Only a newer server says whether it can hear.
    var saysVoice: Bool { lines.first?["voice"]?.bool ?? false }
    /// Only a newer one says it also when that changes.
    var saysWhenItStopsHearing: Bool { lines.first?["stops"]?.bool ?? false }
    /// Only a newer one takes pictures while nobody asks for anything.
    var hasLiveView: Bool { lines.first?["liveView"]?.bool ?? false }
    /// What the core told it that pictures come for.
    var views: [String] { lines.compactMap { $0["view"]?.string } }
    var pictures: [JSONValue] { lines.filter { $0["picture"] != nil } }
    /// What the server took as spoken words, with `words`, `final`, and `cut` if it knows that.
    var words: [JSONValue] { lines.filter { $0["words"] != nil } }
    var questions: [String] { lines.compactMap { $0["asked"]?.string } }

    init(_ options: [String: JSONValue] = [:]) async throws {
        let script = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "Server/serve.py")
        process.executableURL = URL(filePath: try #require(Self.python))
        process.arguments = [script.path, JSONValue.object(options).text]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        output.fileHandleForReading.readabilityHandler = { [weak self] in self?.take($0.availableData) }
        process.terminationHandler = { [ended] _ in ended.signal() }
        try process.run()
        try await eventually(within: 30) { self.port != 0 }
    }

    deinit { end() }

    func end() {
        output.fileHandleForReading.readabilityHandler = nil
        guard process.isRunning else { return }
        process.terminate()
        kill(process.processIdentifier, SIGCONT)
        // `waitUntilExit` can miss the end and then waits for ever.
        if ended.wait(timeout: .now() + 5) == .timedOut { kill(process.processIdentifier, SIGKILL) }
    }

    /// Its recogniser fails, or works again.
    func hears(_ works: Bool) throws { try input.fileHandleForWriting.write(contentsOf: Data("{\"hearing\": \(works)}\n".utf8)) }

    /// Takes nothing from the network any more, as when the connection is stuck.
    func freeze() { kill(process.processIdentifier, SIGSTOP) }
    func thaw() { kill(process.processIdentifier, SIGCONT) }

    var place: ServerPlace { get throws { try ServerPlace("127.0.0.1:\(port)") } }

    private func take(_ data: Data) {
        lock.withLock {
            rest += data
            while let end = rest.firstIndex(of: 10) {
                if let line = try? JSONValue(parsing: String(decoding: rest[rest.startIndex..<end], as: UTF8.self)) {
                    told.append(line)
                }
                rest = Data(rest[(end + 1)...])
            }
        }
    }
}

struct TookTooLong: Error {}

@MainActor func eventually(within seconds: Double = 60, _ isTrue: () -> Bool) async throws {
    let end = ContinuousClock.now + .seconds(seconds)
    while !isTrue() {
        guard ContinuousClock.now < end else { throw TookTooLong() }
        try await Task.sleep(for: .milliseconds(1))
    }
}

/// Writes down when each action reached the made-up computer.
@MainActor final class TimedInput: InputPerforming {
    let computer: PracticeComputer
    var performed: [(action: Action, at: ContinuousClock.Instant)] = []
    init(_ computer: PracticeComputer) { self.computer = computer }
    func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) {
        performed.append((action, .now))
        computer.perform(action, expecting: expecting, reply: reply)
    }
    func releaseAll() { computer.releaseAll() }
}

/// The app's session with the real core and the real connection. Its computer, screen and microphone are made up.
@MainActor final class WholeApp {
    let clock = SystemClock()
    let world = PracticeWorld()
    let input: TimedInput
    let screen = FakeScreen()
    let microphone = FakeMicrophone()
    let link: ServerConnection
    let session: Session
    /// When each kind of event came from the server.
    var actions: [ContinuousClock.Instant] = []
    /// The server has said what it can do.
    private(set) var isReady = false

    init(_ place: ServerPlace, token: ServerToken? = nil, speed: ActionSpeed = .fast, settings: JSONValue = [:], hearing: (any WordHearing)? = nil) {
        let computer = PracticeComputer(world: world, clock: clock)
        input = TimedInput(computer)
        link = .semafore(to: place, token: token, clock: clock)
        session = Session(
            core: RustCore(settings: settings), screen: screen, microphone: microphone, targets: computer, input: input, link: link,
            clock: clock, destination: "a test", speed: speed, hearing: hearing)
        let pass = link.onEvent
        link.onEvent = { [unowned self] event in
            if case .action = event { actions.append(.now) }
            pass?(event)
            if case .ready = event { isReady = true }
        }
    }

    func connected() async throws {
        session.connect()
        try await eventually { self.session.linkState == .connected && self.session.bar != .offline }
    }

    /// A step in the server's line format.
    static func click(_ id: String) -> String {
        let control = PracticeWorld.find(id)!
        return "click \(Int(control.centre.x)) \(Int(control.centre.y)) \(control.role.split(separator: " ").last!) \"\(control.label)\"\n"
    }
}
