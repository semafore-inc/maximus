import Foundation
import MaximusKit

/// Recognises words on this Mac with NVIDIA's Nemotron, in a program of its own that the app starts. Nothing leaves this Mac.
@MainActor public final class LocalHearing: WordHearing {
    public var onWords: ((HeardWords) -> Void)?
    /// The files are there, but not as they were published. Nothing was started. `HearingDownload.areNotGenuine` takes it from here.
    public var onNotGenuine: (() -> Void)? {
        get { helper.onNotGenuine }
        set { helper.onNotGenuine = newValue }
    }
    private let helper: Helper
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
        self.init(command: { files.command(port: $0) }, isGenuine: { files.areGenuine() })
    }

    init(command: @escaping @Sendable (UInt16) -> [String], isGenuine: @escaping @Sendable () -> Bool, timing: Helper.Timing = .init()) {
        let settings = URLSessionConfiguration.ephemeral
        settings.connectionProxyDictionary = [:]  // one that is set for something else knows nothing of this program
        helper = Helper(command: command, isGenuine: isGenuine, timing: timing, web: URLSession(configuration: settings))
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
        sentence = helper.door.map { [helper] door in
            Sentence(door, isOurs: { helper.holds(door, from: $0) }, onWords: { [weak self] in self?.onWords?($0) })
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
