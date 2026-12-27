import Foundation
import Testing

@testable import MaximusHearing

/// Whether files are the published ones, with made-up files that are not.
@Suite struct HearingFilesTests {
    private func with(_ work: (HearingFiles) throws -> Void) throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "hearing-files-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        let files = HearingFiles(folder: folder)
        for part in ["bin", "lib"] { try FileManager.default.createDirectory(at: files.release.appending(path: part), withIntermediateDirectories: true) }
        try Data("program".utf8).write(to: files.release.appending(path: "bin/nemo-speech"))
        try Data("model".utf8).write(to: files.model)
        try work(files)
    }

    private func isChanged(_ files: HearingFiles) throws {
        let look = try files.compared()
        #expect(look == nil)
    }

    @Test func otherFilesAreNotThePublishedOnes() throws {
        try with { try isChanged($0) }
    }

    @Test func aFileThatCannotBeReadIsNoChangedOne() throws {
        try with { files in
            let program = files.release.appending(path: "bin/nemo-speech")
            try FileManager.default.setAttributes([.posixPermissions: 0], ofItemAtPath: program.path)
            #expect(throws: (any Error).self) { try files.compared() }
        }
    }

    /// Reading once more would not bring it back.
    @Test func aFileThatIsGoneIsAChange() throws {
        try with { files in
            try FileManager.default.removeItem(at: files.release.appending(path: "lib"))
            try isChanged(files)
        }
        try isChanged(HearingFiles(folder: URL(filePath: "/nowhere-\(UUID().uuidString)")))
    }
}
