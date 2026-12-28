import Foundation
import MaximusKit
import Testing

@testable import MaximusHearing

/// Another model for whole sentences, in a program of its own. The real one has never run here: these tests use a made-up program and
/// made-up files.
@MainActor @Suite(.serialized) final class SecondModelTests {
    private var notes: [String] = []
    private let folder = FileManager.default.temporaryDirectory.appending(path: "second-\(UUID().uuidString)")
    private var asked: URL { folder.appending(path: "asked") }

    init() throws { try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) }
    deinit { try? FileManager.default.removeItem(at: folder) }

    private func hearing(_ answer: String, isGenuine: Bool = true, limits: HeardTwice.Limits = .init(patience: .seconds(20), both: .seconds(20))) -> LocalHearing {
        let asked = asked.path
        let model = SecondModel(
            name: "Made-up", kind: .llama, keyName: "LLAMA_API_KEY",
            command: { ["/usr/bin/python3", LocalHearingTests.script, String($0), "whole=\(answer)", asked] },
            compare: { isGenuine ? LocalHearingTests.fits : nil })
        let hearing = LocalHearing(
            command: { ["/usr/bin/python3", LocalHearingTests.script, String($0), "good=Yes, but 16383."] }, compare: { LocalHearingTests.fits },
            timing: .init(pauses: [.milliseconds(50)]), hearsTwice: true, second: model, limits: limits)
        hearing.note = { [weak self] in self?.notes.append($0) }
        hearing.open()
        return hearing
    }

    private func final(_ hearing: LocalHearing) async -> HeardWords {
        hearing.start()
        hearing.hear([Float](repeating: 0.5, count: 16_000))
        return await withCheckedContinuation { over in hearing.finish { over.resume(returning: $0) } }
    }

    @Test func itHearsWholeSentencesOnceItIsReady() async throws {
        let hearing = hearing("Yes, but 16,383!")
        defer { hearing.close() }
        #expect(await until { hearing.otherDoor != nil })
        #expect(hearing.isReady, "it starts after the first one")
        #expect(await final(hearing).text == "Yes, but 16,383!")
        let request = String(decoding: try Data(contentsOf: asked), as: UTF8.self)
        #expect(request.contains("name=\"language\"\r\n\r\nen\r\n") && request.contains("name=\"temperature\"\r\n\r\n0\r\n"))
    }

    @Test func withoutItTheFirstOneHearsTwice() async {
        let hearing = hearing("Never used.", isGenuine: false)
        defer { hearing.close() }
        #expect(await until { notes.contains { $0.contains("not what their makers published") } })
        #expect(hearing.otherDoor == nil && hearing.isReady)
        #expect(await final(hearing).text == "Yes, but 16383.")
    }

    @Test func oneThatIsAlwaysLateIsStartedAnewAndTheFirstOneStays() async {
        let hearing = hearing("late", limits: .init(patience: .milliseconds(50)))
        defer { hearing.close() }
        #expect(await until { hearing.otherDoor != nil })
        let (door, other) = (hearing.door, hearing.otherDoor)
        for n in 1...SecondModel.mostLate {
            #expect(hearing.otherDoor == other, "\(n)")
            #expect(await final(hearing).first == nil)
        }
        #expect(hearing.otherDoor != other && hearing.door == door)
        #expect(await until { hearing.otherDoor != nil })
    }

    /// Then it had hardly any time, which says nothing about it.
    @Test func aSlowFirstTextIsNotItsFault() async {
        let hearing = hearing("late", limits: .init(patience: .seconds(20), both: .milliseconds(1)))
        defer { hearing.close() }
        #expect(await until { hearing.otherDoor != nil })
        let other = hearing.otherDoor
        for _ in 0...SecondModel.mostLate { #expect(await final(hearing).first == nil) }
        #expect(hearing.otherDoor == other)
    }

    @Test func bothEndWithTheApp() async {
        let hearing = hearing("Yes.")
        #expect(await until { hearing.otherDoor != nil })
        hearing.close()
        #expect(hearing.otherDoor == nil && !hearing.isReady)
        try? await Task.sleep(for: .milliseconds(300))
        #expect(hearing.otherDoor == nil)
    }

    // MARK: Its files

    /// As `get.sh nano` leaves them: the archive, what was in it, and the two parts of the model.
    private func files(hasFolder: Bool = true) throws -> NanoFiles {
        let source = folder.appending(path: "source"), inside = source.appending(path: hasFolder ? "llama-b13742/bin" : "bin")
        try FileManager.default.createDirectory(at: inside, withIntermediateDirectories: true)
        try Data("program".utf8).write(to: inside.appending(path: "llama-server"))
        try Data("library".utf8).write(to: inside.appending(path: "libllama.dylib"))
        var files = NanoFiles(folder: folder)
        try #require(try Tool.succeeds("/usr/bin/tar", ["-czf", folder.appending(path: files.archive.name).path, "-C", source.path, "."], within: .seconds(20)))
        let made = hasFolder ? source.appending(path: files.release) : source
        try FileManager.default.copyItem(at: made, to: folder.appending(path: files.release))
        for file in [files.words, files.ears] { try Data(file.name.utf8).write(to: folder.appending(path: file.name)) }
        func known(_ file: NanoFiles.File) throws -> NanoFiles.File { .init(name: file.name, sum: try HearingFiles.digest(of: folder.appending(path: file.name))) }
        (files.archive, files.words, files.ears) = (try known(files.archive), try known(files.words), try known(files.ears))
        return files
    }

    @Test(arguments: [true, false]) func thePublishedFilesAreUsed(hasFolder: Bool) throws {
        let files = try files(hasFolder: hasFolder)
        let model = try #require(files.model)
        let look = try model.compare()
        #expect(look != nil)
        let command = model.command(1234)
        #expect(command[0].hasSuffix("/llama-b13742/bin/llama-server") && command.contains("1234") && command.contains("--offline"))
        #expect(command.contains(folder.appending(path: files.words.name).path) && command.contains(folder.appending(path: files.ears.name).path))
        #expect(!command.contains { $0.lowercased().contains("key") }, "others can read the command of a program")
    }

    @Test(arguments: ["llama-b13742/bin/llama-server", "llama-b13742/bin/more.dylib", "cohere-transcribe-2.0-nano-Q8_0.gguf", "llama-b13742-bin-macos-arm64.tar.gz"])
    func aFileThatIsNotThePublishedOneIsNotUsed(name: String) throws {
        let files = try files()
        try Data("something else".utf8).write(to: folder.appending(path: name))
        let look = try #require(files.model).compare()
        #expect(look == nil)
    }

    @Test(arguments: ["llama-b13742", "llama-b13742-bin-macos-arm64.tar.gz", "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"])
    func withoutOneOfTheFilesThereIsNoSuchModel(name: String) throws {
        let files = try files()
        try FileManager.default.removeItem(at: folder.appending(path: name))
        #expect(files.model == nil)
    }
}
