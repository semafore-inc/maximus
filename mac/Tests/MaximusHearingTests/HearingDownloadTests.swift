import Foundation
import MaximusKit
import Testing

@testable import MaximusHearing

/// With small made-up files from a made-up page on this Mac.
@MainActor @Suite(.serialized) final class HearingDownloadTests {
    private let root = FileManager.default.temporaryDirectory.appending(path: "hearing-\(UUID().uuidString)")
    private let page = Process()
    private let name = "maximus-hearing-\(UUID().uuidString)"
    private lazy var settings = UserDefaults(suiteName: name)!
    private var shelf: URL { root.appending(path: "shelf") }
    private var folder: URL { root.appending(path: "voice") }
    private let model = Data((0..<200_000).map { UInt8(truncatingIfNeeded: $0 &* 31 >> 3) })

    deinit {
        if page.isRunning { page.terminate() }
        try? FileManager.default.removeItem(at: root)
        UserDefaults.standard.removePersistentDomain(forName: name)
    }

    private func plan(_ how: String = "good", modelSum: String? = nil, code: String? = nil) throws -> HearingDownload.Plan {
        let files = FileManager.default
        let release = root.appending(path: "made/release")
        for part in ["bin", "lib"] { try files.createDirectory(at: release.appending(path: part), withIntermediateDirectories: true) }
        try Data("program".utf8).write(to: release.appending(path: "bin/nemo"))
        try Data("library".utf8).write(to: release.appending(path: "lib/one.1"))
        try files.createSymbolicLink(atPath: release.appending(path: "lib/one").path, withDestinationPath: "one.1")
        try files.createDirectory(at: shelf, withIntermediateDirectories: true)
        let archive = ["-czf", shelf.appending(path: "release.tar.gz").path, "-C", root.appending(path: "made").path, "release"]
        try #require(try Tool.succeeds("/usr/bin/tar", archive, within: .seconds(60)))
        try model.write(to: shelf.appending(path: "model.gguf"))
        let output = Pipe()
        page.executableURL = URL(filePath: "/usr/bin/python3")
        page.arguments = [URL(filePath: #filePath).deletingLastPathComponent().appending(path: "made_up_page.py").path, shelf.path, how]
        page.standardOutput = output
        try page.run()
        let port = String(decoding: output.fileHandleForReading.availableData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        func item(_ name: String, _ sum: String?) throws -> HearingDownload.Item {
            let file = shelf.appending(path: name)
            return try .init(url: #require(URL(string: "http://127.0.0.1:\(port)/\(name)")), size: Fetch.size(of: file), sum: sum ?? HearingFiles.digest(of: file))
        }
        return try .init(
            folder: folder, archive: item("release.tar.gz", nil), release: "release", code: code ?? HearingFiles.digest(ofCodeIn: release),
            model: item("model.gguf", modelSum))
    }

    private var asked: [String] {
        ((try? String(contentsOf: shelf.appending(path: "asked"), encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
    }

    @Test func nothingIsLoadedBeforeThePersonAsks() async throws {
        let plan = try plan()
        let download = HearingDownload(plan, settings: settings)
        #expect(download.state == .missing(left: plan.archive.size + 200_000, of: plan.archive.size + 200_000))
        try await Task.sleep(for: .milliseconds(200))
        #expect(asked.isEmpty && !FileManager.default.fileExists(atPath: folder.path))
        #expect(HearingDownload(plan, isPossible: false, settings: settings).state == .impossible)
    }

    @Test func bothFilesAreLoadedAndPutInTheirPlace() async throws {
        let plan = try plan()
        let download = HearingDownload(plan, settings: settings)
        #expect(download.state != .ready)
        download.load()
        #expect(download.state == .loading(done: 0, of: plan.archive.size + 200_000))
        download.load()
        #expect(await until { download.state == .ready })
        #expect(try Data(contentsOf: folder.appending(path: "model.gguf")) == model)
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path).sorted() == ["model.gguf", "release"])
        #expect(asked == ["release.tar.gz all", "model.gguf all"])
        #expect(HearingDownload(plan, settings: settings).state == .ready)
    }

    /// Also if the page sends everything once more.
    @Test(arguments: ["good", "whole"]) func itGoesOnWhereItStopped(how: String) async throws {
        let plan = try plan(how)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try model.prefix(150_000).write(to: folder.appending(path: "model.gguf.part"))
        let download = HearingDownload(plan, settings: settings)
        #expect(download.state == .missing(left: plan.archive.size + 50_000, of: plan.archive.size + 200_000))
        download.load()
        #expect(await until { download.state == .ready })
        #expect(asked.last == "model.gguf bytes=150000-")
        #expect(try Data(contentsOf: folder.appending(path: "model.gguf")) == model)
    }

    @Test func aPauseKeepsWhatIsThere() async throws {
        let plan = try plan("slow")
        try FileManager.default.createDirectory(at: folder.appending(path: "release"), withIntermediateDirectories: true)
        let download = HearingDownload(plan, settings: settings)
        download.load()
        #expect(await until { Fetch.size(of: folder.appending(path: "model.gguf.part")) == 1000 })
        download.pause()
        #expect(download.state == .missing(left: 199_000, of: 200_000))
        try await Task.sleep(for: .milliseconds(300))
        #expect(download.state == .missing(left: 199_000, of: 200_000))
        download.load()
        #expect(await until { asked.last == "model.gguf bytes=1000-" })
        download.pause()
    }

    /// Quitting is no pause.
    @Test func itGoesOnAtTheNextStartUnlessThePersonPausedIt() async throws {
        let plan = try plan("slow")
        try FileManager.default.createDirectory(at: folder.appending(path: "release"), withIntermediateDirectories: true)
        let never = HearingDownload(plan, settings: settings)
        never.goOn()
        #expect(never.state == .missing(left: 200_000, of: 200_000))
        let first = HearingDownload(plan, settings: settings)
        first.load()
        let next = HearingDownload(plan, settings: settings)
        next.goOn()
        #expect(next.state == .loading(done: 0, of: 200_000))
        first.pause()
        next.pause()
        let last = HearingDownload(plan, settings: settings)
        last.goOn()
        #expect(last.state == .missing(left: plan.left, of: 200_000))
    }

    /// The run before may still hold the file.
    @Test func pausingAndGoingOnManyTimesHarmsNothing() async throws {
        let plan = try plan("steady")
        let download = HearingDownload(plan, settings: settings)
        for n in 0..<12 {
            download.load()
            if n % 3 > 0 { try await Task.sleep(for: .milliseconds(n * 3)) }
            download.pause()
        }
        download.load()
        #expect(await until { download.state != .checking && !isLoading(download) })
        #expect(download.state == .ready)
        #expect(try Data(contentsOf: folder.appending(path: "model.gguf")) == model)
    }

    private func isLoading(_ download: HearingDownload) -> Bool { if case .loading = download.state { true } else { false } }

    /// Nobody can press anything while it is checked, so that has to come to an end.
    @Test func aToolThatHangsIsNotWaitedFor() throws {
        let began = ContinuousClock.now
        #expect(try !Tool.succeeds("/bin/sleep", ["30"], within: .milliseconds(200)))
        #expect(began.duration(to: .now) < .seconds(5))
        #expect(try !Tool.succeeds("/usr/bin/false", [], within: .seconds(60)))
        #expect(try Tool.succeeds("/usr/bin/true", [], within: .seconds(60)))
        #expect(throws: (any Error).self) { try Tool.succeeds("/nowhere", [], within: .seconds(1)) }
    }

    @Test func aFileThatIsNotThePublishedOneIsDeleted() async throws {
        let plan = try plan(modelSum: "0")
        let download = HearingDownload(plan, settings: settings)
        download.load()
        #expect(await until { download.state == .failed(.damaged, left: 200_000) })
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path) == ["release"])
    }

    @Test func aProgramThatIsNotThePublishedOneIsNotPutInItsPlace() async throws {
        let download = HearingDownload(try plan(code: "0"), settings: settings)
        download.load()
        #expect(await until { if case .failed(.damaged, _) = download.state { true } else { false } })
        #expect(!FileManager.default.fileExists(atPath: folder.appending(path: "release").path))
    }

    @Test func filesThatWereChangedLaterAreLoadedAgain() async throws {
        let plan = try plan()
        let download = HearingDownload(plan, settings: settings)
        download.load()
        #expect(await until { download.state == .ready })
        try Data("other".utf8).write(to: folder.appending(path: "release/bin/nemo"))
        download.areNotGenuine()
        #expect(download.state == .failed(.damaged, left: plan.archive.size + 200_000))
        download.load()
        // They are being removed, so there is nothing to pause yet.
        download.pause()
        #expect(download.state == .checking)
        #expect(await until { download.state == .ready })
        #expect(try HearingFiles.digest(ofCodeIn: folder.appending(path: "release")) == plan.code)
    }

    /// The person has asked for them once, so nobody has to press anything. But whatever changes them could do so again and again.
    @Test func changedFilesComeAgainByThemselvesOnce() async throws {
        let plan = try plan()
        let download = HearingDownload(plan, settings: settings)
        download.load()
        #expect(await until { download.state == .ready })
        try Data("other".utf8).write(to: folder.appending(path: "model.gguf"))
        download.replaceIfNotGenuine()
        #expect(download.state == .checking)
        #expect(await until { download.state == .ready })
        #expect(try Data(contentsOf: folder.appending(path: "model.gguf")) == model)
        download.replaceIfNotGenuine()
        #expect(download.state == .failed(.damaged, left: plan.archive.size + 200_000))
    }

    /// Somebody who deletes them wants the space, and gets them back only after a press.
    @Test func deletedFilesDoNotComeBackByThemselves() async throws {
        let plan = try plan()
        let download = HearingDownload(plan, settings: settings)
        download.load()
        #expect(await until { download.state == .ready })
        try FileManager.default.removeItem(at: folder.appending(path: "model.gguf"))
        download.replaceIfNotGenuine()
        #expect(download.state == .missing(left: 200_000, of: 200_000))
    }

    @Test func filesThatCouldNotBeReadAreNotLoadedAgain() async throws {
        let plan = try plan()
        let download = HearingDownload(plan, settings: settings)
        download.areUnreadable()
        #expect(download.state == .missing(left: plan.archive.size + 200_000, of: plan.archive.size + 200_000), "it is about files that are there")
        download.load()
        #expect(await until { download.state == .ready })
        let before = asked
        download.areUnreadable()
        #expect(download.state == .failed(.unreadable, left: 0))
        download.load()
        #expect(download.state == .checking)
        #expect(await until { download.state == .ready })
        #expect(asked == before)
    }

    @Test func withoutAConnectionItSaysSoAndCanBeTriedAgain() async throws {
        let plan = try plan()
        page.terminate()
        #expect(await until { !page.isRunning })
        let download = HearingDownload(plan, settings: settings)
        download.load()
        #expect(await until { download.state == .failed(.offline, left: plan.left) })
    }
}
