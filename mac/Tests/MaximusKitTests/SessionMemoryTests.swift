import Foundation
import MaximusDemo
import Testing

@testable import MaximusKit

private let mom = "Mom is Mama in WhatsApp"

/// Between the core, which decides what is remembered, and the file. The core only says what a test wants.
@MainActor struct SessionMemoryTests {
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) {}
        func send(_ frame: CapturedFrame) {}
        func drop(_ why: Dropping) {}
        func send(samples: [Float]) {}
    }

    private let core = Recorder(), link = Link(), file = FakeFile(), clock = ManualClock(), memory: Memory, session: Session
    private var shown: [String] { session.remembered.map(\.line) }

    init() {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        memory = Memory(file)
        session = Session(
            core: core, screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: link, clock: clock,
            destination: "test")
    }

    private func keep(_ line: String = mom, _ id: String = "k1") {
        core.answers["keep"] = #"[{"effect":"keep","id":"\#(id)","text":"\#(line)"}]"#
        link.onEvent?(.keep(["id": .string(id)]))
    }
    /// What the core heard about the memory, in its order.
    private var told: [JSONValue] {
        core.events.filter { $0["event"] == "kept" || $0["settings"]?["facts"] != nil }
    }
    private func facts(_ lines: JSONValue) -> JSONValue { ["event": "settings", "settings": ["facts": lines]] }
    private func kept(_ saved: Bool, _ id: String = "k1") -> JSONValue { ["event": "kept", "id": .string(id), "saved": .bool(saved)] }

    @Test func theCoreGetsWhatTheServerSaysAboutIt() {
        link.onEvent?(.keep(["id": "k1"]))
        #expect(core.events == [["event": "keep", "message": ["id": "k1"]]])
    }

    /// First the file, then the list for the server, and only then that it is saved.
    @Test func aLineIsWrittenBeforeAnybodyHearsOfIt() {
        session.use(memory)
        keep()
        #expect(told == [facts([]), facts([.string(mom)]), kept(true)])
        #expect(shown == [mom] && session.approval == nil)
        #expect(Memory(file).lines == [mom])
    }

    @Test func undoInTheBarTakesItOut() {
        session.use(memory)
        keep()
        session.undoRemembered("k1")
        #expect(told.suffix(2) == [facts([]), kept(false)])
        #expect(shown.isEmpty && Memory(file).lines.isEmpty)
        session.undoRemembered("k1")
        #expect(told.count == 5, "there is nothing left to take back")
    }

    @Test func soDoesTheCore() {
        session.use(memory)
        keep()
        core.answers["keep"] = #"[{"effect":"keep_undo","id":"k1"}]"#
        link.onEvent?(.keep(["id": "k1", "undo": true]))
        #expect(told.suffix(2) == [facts([]), kept(false)])
        #expect(shown.isEmpty && memory.lines.isEmpty)
    }

    @Test func whatCouldNotBeWrittenIsNotSaidToBe() {
        session.use(memory)
        file.isBroken = true
        keep()
        #expect(told == [facts([]), kept(false)])
        #expect(shown.isEmpty && session.problem == Memory.cannotWrite)
    }

    /// The line must not look gone while it is still in the file.
    @Test func anUndoThatFailsSaysSo() {
        session.use(memory)
        keep()
        file.isBroken = true
        session.undoRemembered("k1")
        #expect(told.last == kept(true))
        #expect(shown == [mom] && session.problem == Memory.cannotWrite && memory.lines == [mom])
    }

    @Test func withoutAMemoryNothingIsSaved() {
        keep()
        #expect(told == [kept(false)])
        #expect(shown.isEmpty && session.problem != nil)
    }

    @Test func deletingInSettingsTellsTheCoreAndTheBar() {
        session.use(memory)
        keep()
        keep("I like short mails", "k2")
        session.forgot(memory.remove(mom) ?? [])
        #expect(told.suffix(2) == [facts(["I like short mails"]), kept(false)])
        #expect(shown == ["I like short mails"])
        session.forgot(memory.removeAll() ?? [])
        #expect(told.suffix(2) == [facts([]), kept(false, "k2")])
        #expect(shown.isEmpty)
    }

    @Test func offIsToldAsNothing() {
        session.use(memory)
        memory.turn(on: false)
        session.forgot([])
        #expect(told.last == facts(.null))
    }

    /// Another core gives its names anew, so "k1" can be another line there.
    @Test func anotherSessionKnowsNoOldNames() {
        #expect(memory.add(mom, as: "k1"))
        session.use(memory)
        #expect(memory.undo("k1"))
        #expect(memory.lines == [mom])
    }

    @Test func theLineInTheBarGoesWithTheNextRequest() {
        session.use(memory)
        keep()
        session.clearRemembered("k1")
        #expect(shown.isEmpty && memory.lines == [mom], "putting it away is no undo")
        keep("I like short mails", "k2")
        clock.advance(by: 8_000)
        #expect(shown.count == 1, "nothing was asked since")
        session.submit("open Mail")
        #expect(shown.isEmpty && memory.lines.count == 2)
    }

    /// Nobody was asked about it, so it must not be gone before it could be read.
    @Test func aQuickRequestLeavesTimeToReadIt() {
        session.use(memory)
        keep()
        clock.advance(by: 1_000)
        session.submit("open Mail")
        clock.advance(by: 6_900)
        #expect(shown == [mom])
        clock.advance(by: 200)
        #expect(shown.isEmpty && memory.lines == [mom])
    }

    /// One request can bring five lines, and each can be the wrong one.
    @Test func eachLineIsShownAndTakenBackByItself() {
        session.use(memory)
        keep()
        keep("I like short mails", "k2")
        #expect(shown == [mom, "I like short mails"])
        session.undoRemembered("k1")
        #expect(shown == ["I like short mails"] && memory.lines == ["I like short mails"])
        #expect(told.last == kept(false))
    }

    /// Nobody finds out what the person keeps from a log that they send with a report.
    @Test func theLogNeverHoldsTheLine() {
        session.use(memory)
        keep()
        session.undoRemembered("k1")
        #expect(!session.log.joined().contains("Mom"))
    }
}
