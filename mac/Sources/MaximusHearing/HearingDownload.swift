import Foundation
import MaximusKit
import Observation

/// Gets the program and the speech model, once, from the pages of their makers. `server/voice-on-mac.sh` can go on with what this has
/// begun, and the other way round.
@MainActor @Observable public final class HearingDownload: HearingFilesLoading {
    struct Item: Sendable {
        let url: URL
        let size: Int64
        let sum: String
        var name: String { url.lastPathComponent }
    }

    struct Plan: Sendable {
        let folder: URL
        let archive: Item
        /// The folder in the archive.
        let release: String
        /// As `HearingFiles.digest(ofCodeIn:)` makes it.
        let code: String
        let model: Item

        static func usual(_ folder: URL) -> Plan {
            let files = HearingFiles(folder: folder)
            let program = URL(string: "https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.4.0/\(files.release.lastPathComponent).tar.gz")!
            let model = URL(
                string: "https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b/resolve/ebe59e5a817142986528bbbee5dba8db7b38ed50/"
                    + files.model.lastPathComponent)!
            return Plan(
                folder: folder,
                archive: Item(url: program, size: 7_201_714, sum: "0062fde374788ef9dd723154d8f07c4e208520678e8273adaf562d4682887a09"),
                release: files.release.lastPathComponent, code: HearingFiles.code,
                model: Item(url: model, size: 699_872_960, sum: HearingFiles.modelSum))
        }

        var hasProgram: Bool { FileManager.default.fileExists(atPath: folder.appending(path: release).path) }
        var hasModel: Bool { FileManager.default.fileExists(atPath: folder.appending(path: model.name).path) }
        var missing: [Item] { (hasProgram ? [] : [archive]) + (hasModel ? [] : [model]) }
        func part(_ item: Item) -> URL { folder.appending(path: item.name + ".part") }
        /// Of the missing ones, how much is there already.
        var begun: Int64 { missing.reduce(0) { $0 + min($1.size, Fetch.size(of: part($1))) } }
        var all: Int64 { missing.reduce(0) { $0 + $1.size } }
        var left: Int64 { all - begun }
        /// All the free space that this takes from here on. Unpacked, the program takes three times as much.
        var needed: Int64 { left + (hasProgram ? 0 : 3 * archive.size) }
    }

    public private(set) var state: HearingFilesState
    @ObservationIgnored private let plan: Plan
    /// Remembers across starts that the person has asked, and has not paused it since.
    @ObservationIgnored private let settings: UserDefaults
    static let wanted = "hearingDownloadIsWanted"
    /// The newest run. A paused one can still take a moment to let go of its file.
    @ObservationIgnored private var run: Task<Void, Never>?
    @ObservationIgnored private var isLoading = false
    @ObservationIgnored private var areDamaged = false
    @ObservationIgnored private var hasReplaced = false
    @ObservationIgnored private var shownAt = ContinuousClock.now

    public convenience init(folder: URL? = nil) {
        #if arch(arm64)
            self.init(.usual(folder ?? HearingFiles.usual))
        #else
            self.init(.usual(folder ?? HearingFiles.usual), isPossible: false)
        #endif
    }

    init(_ plan: Plan, isPossible: Bool = true, settings: UserDefaults = .standard) {
        (self.plan, self.settings) = (plan, settings)
        state = !isPossible ? .impossible : Self.resting(plan)
    }

    private static func resting(_ plan: Plan) -> HearingFilesState { plan.missing.isEmpty ? .ready : .missing(left: plan.left, of: plan.all) }

    /// For the start of the app. Goes on only with what the person has asked for and not paused.
    public func goOn() {
        if settings.bool(forKey: Self.wanted) { load() }
    }

    public func load() {
        guard !isLoading, state != .ready, state != .impossible else { return }
        isLoading = true
        settings.set(true, forKey: Self.wanted)
        let (plan, all) = (plan, plan.all)
        let removes = areDamaged
        state = removes || plan.missing.isEmpty ? .checking : .loading(done: plan.begun, of: all)
        run = Task { [weak self, before = run] in
            await before?.value  // never two on the same file
            var outcome: HearingFilesState?
            do {
                try Task.checkCancellation()
                if removes { try await Self.away { try Self.removeAll(plan) } }
                self?.areDamaged = false
                try await self?.loadAll(plan)
                outcome = .ready
            } catch where Task.isCancelled { outcome = nil } catch {
                outcome = .failed((error as? LoadFailure)?.problem(needed: plan.needed) ?? .other, left: plan.left)
            }
            guard let self, !Task.isCancelled else { return }
            isLoading = false
            if outcome == .ready { settings.removeObject(forKey: Self.wanted) }
            if let outcome { state = outcome }
        }
    }

    public func pause() {
        guard state != .checking else { return }  // everything is there, and in a few seconds it is ready
        settings.removeObject(forKey: Self.wanted)
        guard isLoading else { return }
        run?.cancel()
        isLoading = false
        state = Self.resting(plan)
    }

    /// The files on this Mac are not the published ones any more, so `load` begins from nothing. `LocalHearing` finds that out.
    public func areNotGenuine() {
        guard state == .ready else { return }
        // Somebody has deleted them, and may want the space.
        guard plan.missing.isEmpty else { return state = Self.resting(plan) }
        areDamaged = true
        state = .failed(.damaged, left: plan.archive.size + plan.model.size)
    }

    /// The same for the app, where they come again by themselves, because the person has asked for them before. Only once each time that
    /// the app runs, because whatever changes them may do it again, and each time is 700 MB.
    public func replaceIfNotGenuine() {
        areNotGenuine()
        guard areDamaged, !hasReplaced else { return }
        hasReplaced = true
        load()
    }

    /// They are there, but could not be read. That says nothing about what is in them, so they are kept, and `load` only looks again.
    public func areUnreadable() {
        if state == .ready { state = .failed(.unreadable, left: 0) }
    }

    // MARK: Loading

    private func loadAll(_ plan: Plan) async throws {
        try FileManager.default.createDirectory(at: plan.folder, withIntermediateDirectories: true)
        let (missing, all) = (plan.missing, plan.all)
        guard !missing.isEmpty else { return }
        state = .loading(done: plan.begun, of: all)
        let free = try plan.folder.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage
        if let free, free < plan.needed { throw LoadFailure(.noSpace) }  // a full disk is trouble for everybody
        var before: Int64 = 0
        for item in missing {
            let start = before
            try await Fetch.load(item.url, to: plan.part(item), size: item.size) { done in
                Task { @MainActor [weak self] in self?.show(start + done, of: all) }
            }
            before += item.size
        }
        try Task.checkCancellation()
        state = .checking
        try await Self.away { for item in missing { try Self.put(item, plan) } }
    }

    private func show(_ done: Int64, of all: Int64) {
        guard case .loading(let shown, _) = state, done > shown, shownAt.duration(to: .now) > .milliseconds(200) else { return }
        shownAt = .now
        state = .loading(done: done, of: all)
    }

    private nonisolated static func away(_ work: @escaping @Sendable () throws -> Void) async throws { try await Task.detached(operation: work).value }

    private nonisolated static func removeAll(_ plan: Plan) throws {
        for item in [plan.release, plan.model.name] where FileManager.default.fileExists(atPath: plan.folder.appending(path: item).path) {
            try FileManager.default.removeItem(at: plan.folder.appending(path: item))
        }
    }

    /// Compares the file, and puts it in its place only when it is whole.
    private nonisolated static func put(_ item: Item, _ plan: Plan) throws {
        let (files, part) = (FileManager.default, plan.part(item))
        guard try HearingFiles.digest(of: part) == item.sum else {
            try files.removeItem(at: part)
            throw LoadFailure(.damaged)
        }
        guard item.name == plan.archive.name else { return try files.moveItem(at: part, to: plan.folder.appending(path: item.name)) }
        let unpacked = plan.folder.appending(path: "unpacked")
        try? files.removeItem(at: unpacked)
        try files.createDirectory(at: unpacked, withIntermediateDirectories: false)
        defer { try? files.removeItem(at: unpacked) }
        let isWhole = try Tool.succeeds("/usr/bin/tar", ["-xzf", part.path, "-C", unpacked.path], within: .seconds(60))  // it takes less than 1 s
        let release = unpacked.appending(path: plan.release)
        guard isWhole else { throw LoadFailure(.other) }
        guard try HearingFiles.digest(ofCodeIn: release) == plan.code else { throw LoadFailure(.damaged) }
        try files.moveItem(at: release, to: plan.folder.appending(path: plan.release))
        try files.removeItem(at: part)
    }
}
