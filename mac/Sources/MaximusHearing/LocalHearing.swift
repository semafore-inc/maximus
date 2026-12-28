import Foundation
import MaximusKit
import os

private let log = Logger(subsystem: "inc.semafore.maximus", category: "hearing")

/// Recognises words on this Mac with NVIDIA's Nemotron, in a program of its own that the app starts. Nothing leaves this Mac.
///
/// Each sentence is heard twice: see `HeardTwice`.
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
    /// The program of the model that hears whole sentences, if that is another one.
    private let other: Helper?
    /// What can hear a whole sentence once more, the best one first. The first one that is ready does it.
    private let again: [Again]
    private let limits: HeardTwice.Limits
    /// For the log. It never gets a word of what was said.
    var note: (String) -> Void = { log.notice("\($0, privacy: .public)") }
    private var sentence: HeardTwice?
    /// Some words of the sentence were heard already.
    private var hasWords = false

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
        let place = folder ?? HearingFiles.usual
        let files = HearingFiles(folder: place)
        self.init(command: { files.command(port: $0) }, compare: { try files.compared() }, hearsTwice: true, second: NanoFiles(folder: place).model)
    }

    init(
        command: @escaping @Sendable (UInt16) -> [String], compare: @escaping @Sendable () throws -> Helper.Look?, timing: Helper.Timing = .init(),
        patience: Duration = .seconds(4), hearsTwice: Bool = false, second: SecondModel? = nil,
        limits: HeardTwice.Limits = .init()
    ) {
        (self.patience, self.limits) = (patience, limits)
        let settings = URLSessionConfiguration.ephemeral
        settings.connectionProxyDictionary = [:]  // one that is set for something else knows nothing of this program
        let web = URLSession(configuration: settings)
        let helper = Helper(command: command, compare: compare, timing: timing, web: web)
        let other = second.map {
            Helper(command: $0.command, compare: $0.compare, timing: timing, web: web, keyName: $0.keyName, mostStuck: SecondModel.mostLate)
        }
        let own = second.flatMap { second in other.map { Again(second.kind, in: $0, isShared: false) } }
        let again = [own, hearsTwice ? Again(.nemo, in: helper, isShared: true) : nil].compactMap(\.self)
        (self.helper, self.other, self.again) = (helper, other, again)
        // Its start must not make the first words wait.
        helper.onOpen = { [weak other] in other?.start() }
        guard let second, let other else { return }
        other.onOpen = { [weak self] in self?.note("\(second.name) hears whole sentences from now on") }
        other.onNotGenuine = { [weak self] in self?.note("the files of \(second.name) are not what their makers published, so they are not used") }
        other.onUnreadable = { [weak self] in self?.note("the files of \(second.name) could not be read") }
    }

    /// Starts the program, which takes about 420 MB of memory until `close`, and after it the one of the second model, if there is one.
    /// Does nothing if they run already.
    public func open() { helper.start() }

    /// Ends it. It also ends when the app does, however that happens.
    public func close() {
        stop()
        helper.stop()
        other?.stop()
    }

    public var isReady: Bool { helper.door != nil }

    public func start() {
        stop()
        hasWords = false
        guard let door = helper.door else { return }
        let first = Sentence(
            door, patience: patience, isOurs: { [helper] in helper.holds(door, from: $0) }, onWords: { [weak self] in self?.heard($0) },
            onVerdict: { [helper] in helper.judge(door, isStuck: $0) })
        sentence = HeardTwice(first, again: again.first(where: \.isReady), limits: limits, note: { [weak self] in self?.note($0) })
    }

    private func heard(_ words: HeardWords) {
        hasWords = hasWords || words.hasWord
        onWords?(words)
    }

    public func hear(_ samples: [Float]) { sentence?.hear(samples) }

    /// Only the first one of a sentence can get all of it. After that nothing more is heard, so another one gets what is known, as cut.
    /// `start`, `stop` and `close` let go of a reply that still waits. It never comes then.
    public func finish(_ reply: @escaping @MainActor (HeardWords) -> Void) {
        guard let sentence else { return reply(HeardWords("", isCut: true)) }
        sentence.finish(hasWords: hasWords, reply)
    }

    public func hurry() { sentence?.hurry() }

    public func stop() {
        sentence?.end()
        sentence = nil
    }

    /// For the tests.
    var door: Helper.Door? { helper.door }
    var otherDoor: Helper.Door? { other?.door }
}
