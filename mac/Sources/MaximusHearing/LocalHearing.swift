import Foundation
import MaximusKit

/// Recognises words on this Mac with NVIDIA's Nemotron, in a program of its own that the app starts. Nothing leaves this Mac.
@MainActor public final class LocalHearing: WordHearing {
    public var onWords: ((HeardWords) -> Void)?
    /// The files are there, but not as they were published. Nothing was started. `HearingDownload.replaceIfNotGenuine` takes it from here.
    public var onNotGenuine: (() -> Void)? {
        get { helper.onNotGenuine }
        set { helper.onNotGenuine = newValue }
    }
    /// The files could not be read. `HearingDownload.areUnreadable` takes it from here.
    public var onUnreadable: (() -> Void)? {
        get { helper.onUnreadable }
        set { helper.onUnreadable = newValue }
    }
    private let helper: Helper
    /// How long a program may take for the end of a sentence before it counts as stuck.
    private let patience: Duration
    private var sentence: Sentence?

    /// Whether this Mac could do it: its chip is the right one, and the files are there. `open` also compares them.
    public static func isPossible(in folder: URL? = nil) -> Bool {
        #if arch(arm64)
            let files = HearingFiles(folder: folder ?? HearingFiles.usual)
            return [files.release, files.model].allSatisfy { FileManager.default.fileExists(atPath: $0.path) }
        #else
            return false
        #endif
    }

    public convenience init(folder: URL? = nil) {
        let files = HearingFiles(folder: folder ?? HearingFiles.usual)
        self.init(command: { files.command(port: $0) }, compare: { try files.compared() })
    }

    init(
        command: @escaping @Sendable (UInt16) -> [String], compare: @escaping @Sendable () throws -> Helper.Look?, timing: Helper.Timing = .init(),
        patience: Duration = .seconds(4)
    ) {
        self.patience = patience
        let settings = URLSessionConfiguration.ephemeral
        settings.connectionProxyDictionary = [:]  // one that is set for something else knows nothing of this program
        helper = Helper(command: command, compare: compare, timing: timing, web: URLSession(configuration: settings))
    }

    /// Starts the program, which takes about 420 MB of memory until `close`. Does nothing if it runs already.
    public func open() { helper.start() }

    /// Ends it. It also ends when the app does, however that happens.
    public func close() {
        stop()
        helper.stop()
    }

    public var isReady: Bool { helper.door != nil }

    public func start() {
        stop()
        sentence = helper.door.map { [helper, patience] door in
            Sentence(
                door, patience: patience, isOurs: { helper.holds(door, from: $0) }, onWords: { [weak self] in self?.onWords?($0) },
                onVerdict: { helper.judge(door, isStuck: $0) })
        }
    }

    public func hear(_ samples: [Float]) { sentence?.hear(samples) }

    /// Only the first one of a sentence can get all of it. After that nothing more is heard, so another one gets what is known, as cut.
    /// `start`, `stop` and `close` let go of a reply that still waits. It never comes then.
    public func finish(_ reply: @escaping @MainActor (HeardWords) -> Void) {
        guard let sentence else { return reply(HeardWords("", isCut: true)) }
        sentence.finish(reply)
    }

    public func stop() {
        sentence?.end()
        sentence = nil
    }

    /// For the tests.
    var door: Helper.Door? { helper.door }
}
