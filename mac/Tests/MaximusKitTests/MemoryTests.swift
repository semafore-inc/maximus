import Foundation
import MaximusKit
import Testing

private let mom = "Mom is Mama in WhatsApp"

/// Stands for the file, and can refuse.
private final class FakeFile: MemoryFiling, @unchecked Sendable {
    var data: Data?
    var isBroken = false
    init(_ text: String? = nil) { data = text.map { Data($0.utf8) } }
    func read() throws -> Data? { data }
    func write(_ data: Data) throws {
        if isBroken { throw CocoaError(.fileWriteOutOfSpace) }
        self.data = data
    }
}

@MainActor struct MemoryTests {
    @Test func aLineIsThereAfterANewStart() {
        let file = FakeFile()
        let memory = Memory(file)
        #expect(memory.facts == .array([]))
        #expect(memory.add(mom, as: "k1"))
        #expect(memory.facts == [.string(mom)])
        #expect(Memory(file).lines == [mom])
    }

    @Test func undoTakesOutJustThisLine() {
        let memory = Memory(FakeFile())
        #expect(memory.add("I like short mails", as: "k1"))
        #expect(memory.add(mom, as: "k2"))
        #expect(memory.undo("k2"))
        #expect(memory.lines == ["I like short mails"])
        #expect(memory.undo("k2"), "it is gone already")
        #expect(memory.undo("k9"), "nobody knows this one")
        #expect(memory.lines == ["I like short mails"])
    }

    @Test func deletingSaysWhichNamesAreGone() {
        let file = FakeFile()
        #expect(Memory(file).add("from before", as: "k1"))
        let memory = Memory(file)
        #expect(memory.add(mom, as: "k1"))
        #expect(memory.add("I like short mails", as: "k2"))
        #expect(memory.remove("from before") == [], "the core has not heard of it since the start")
        #expect(memory.remove(mom) == ["k1"])
        #expect(memory.removeAll() == ["k2"])
        #expect(Memory(file).lines.isEmpty)
    }

    @Test func offKeepsTheLinesAndTellsNobody() {
        let file = FakeFile()
        let memory = Memory(file)
        #expect(memory.add(mom, as: "k1"))
        memory.turn(on: false)
        #expect(memory.facts == .null)
        #expect(!memory.add("I like short mails", as: "k2"))
        let next = Memory(file)
        #expect(next.facts == .null)
        #expect(next.remove("another") == [], "deleting works while it is off")
        next.turn(on: true)
        #expect(next.facts == [.string(mom)])
    }

    @Test func whatIsNotInTheFileIsNotSaidToBe() {
        let file = FakeFile()
        let memory = Memory(file)
        #expect(memory.add(mom, as: "k1"))
        file.isBroken = true
        #expect(!memory.add("I like short mails", as: "k2"))
        #expect(!memory.undo("k1"))
        #expect(memory.removeAll() == nil)
        #expect(memory.lines == [mom])
        #expect(memory.problem?.contains("cannot be written") == true)
        file.isBroken = false
        #expect(memory.undo("k1"))
        #expect(memory.problem == nil)
    }

    @Test(arguments: ["", "{", "[]", #"{"version":2,"on":true,"lines":["x"]}"#])
    func aFileThatCannotBeReadIsNotWrittenOver(_ text: String) {
        let file = FakeFile(text)
        let memory = Memory(file)
        #expect(memory.problem?.contains("cannot be read") == true)
        #expect(!memory.add(mom, as: "k1"))
        memory.turn(on: false)
        #expect(file.data == Data(text.utf8))
        #expect(memory.removeAll() == [])
        #expect(memory.problem == nil)
        #expect(memory.add(mom, as: "k1"))
    }

    @Test func onlyThePersonCanReadTheFile() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "memory-\(UUID().uuidString)/Memory")
        defer { try? FileManager.default.removeItem(at: folder.deletingLastPathComponent()) }
        let file = MemoryFile(folder: folder)
        #expect(try file.read() == nil)
        let memory = Memory(file)
        #expect(memory.add(mom, as: "k1"))
        #expect(memory.add("I like short mails", as: "k2"))
        #expect(Memory(file).lines == [mom, "I like short mails"])
        func rights(_ url: URL) throws -> Int? {
            try FileManager.default.attributesOfItem(atPath: url.path)[.posixPermissions] as? Int
        }
        #expect(try rights(folder) == 0o700)
        #expect(try rights(folder.appending(path: "memory.json")) == 0o600)
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path) == ["memory.json"])
    }
}
