import MaximusDemo
import MaximusRustCore
import Testing

@testable import MaximusKit

/// When marks come, move and go, with a look for the control that answers when the test says so.
@MainActor struct MarkKeeperTests {
    @MainActor private final class Finder: MarkPlacing {
        var finds: [(wish: MarkWish, reply: @MainActor (MarkPlace) -> Void)] = []
        var follows: [(ids: [String], reply: @MainActor ([String: MarkPlace]) -> Void)] = []
        var forgotten: [String] = []
        func find(_ wish: MarkWish, reply: @escaping @MainActor (MarkPlace) -> Void) { finds.append((wish, reply)) }
        func follow(_ ids: [String], reply: @escaping @MainActor ([String: MarkPlace]) -> Void) { follows.append((ids, reply)) }
        func forget(_ ids: [String]) { forgotten += ids }
        var holds: [Bool] = []
        func hold(_ on: Bool) { holds.append(on) }
    }

    private let clock = ManualClock()
    private let finder = Finder()
    private let keeper: MarkKeeper
    private let here = MarkPlace.control(ScreenFrame(x: 100, y: 100, width: 50, height: 20), label: "Save")
    private let there = MarkPlace.control(ScreenFrame(x: 200, y: 100, width: 50, height: 20), label: "Save")

    init() { keeper = MarkKeeper(finder, clock: clock) {} }

    private func draw(_ id: String, _ text: String = "Save", ask: Int = 1, kind: String = "point", display: Int = 1) throws {
        keeper.ask = ask
        keeper.draw(try Action([
            "epoch": 1, "task": "t", "rev": 1, "id": .string(id), "frame": 1, "display": .number(Double(display)),
            "kind": .string(kind), "x": 120, "y": 140, "text": .string(text),
        ]))
    }

    /// First on the estimate and then on the control: that would be a jump.
    @Test func aQuickAnswerShowsTheMarkOnceAndInItsPlace() throws {
        try draw("a")
        #expect(keeper.drawings.isEmpty && finder.finds.first?.wish.name == "Save")
        finder.finds[0].reply(here)
        #expect(keeper.drawings.map(\.place) == [here])
    }

    @Test func aSlowAnswerDoesNotKeepTheMarkBack() throws {
        try draw("a")
        clock.advance(by: MarkKeeper.patienceMs - 1)
        #expect(keeper.drawings.isEmpty)
        clock.advance(by: 1)
        #expect(keeper.drawings.count == 1 && keeper.drawings[0].place == nil)
        finder.finds[0].reply(here)
        #expect(keeper.drawings[0].place == here)
    }

    @Test func anAnswerForAnOlderMarkWithTheSameNameCountsNothing() throws {
        try draw("a")
        try draw("a", "Send")
        finder.finds[0].reply(here)
        #expect(keeper.drawings.isEmpty)
        finder.finds[1].reply(there)
        #expect(keeper.drawings.map(\.place) == [there])
    }

    @Test func itLooksMoreOftenWhileSomethingMoves() throws {
        try draw("a")
        finder.finds[0].reply(here)
        #expect(finder.follows.count == 1)
        finder.follows[0].reply(["a": there])
        #expect(keeper.drawings[0].place == there)
        clock.advance(by: MarkKeeper.quickMs)
        #expect(finder.follows.count == 2)
        finder.follows[1].reply(["a": there])
        clock.advance(by: MarkKeeper.quickMs)
        #expect(finder.follows.count == 2)
        clock.advance(by: MarkKeeper.calmMs)
        #expect(finder.follows.count == 3)
        finder.follows[2].reply([:])
        #expect(keeper.drawings[0].place == there, "no answer changes nothing")
        clock.advance(by: MarkKeeper.calmMs)
        finder.follows[3].reply(["a": .gone])
        #expect(keeper.drawings.isEmpty && finder.forgotten.contains("a"))
        clock.advance(by: 5000)
        #expect(finder.follows.count == 4, "without marks, nobody is asked")
    }

    @Test func onlyANewerRequestTakesMarksAway() throws {
        try draw("a", ask: 2)
        finder.finds[0].reply(here)
        keeper.nextRequest(2)
        keeper.nextRequest(1)
        #expect(keeper.drawings.count == 1)
        try draw("b", ask: 3)
        finder.finds[1].reply(there)
        #expect(keeper.drawings.map(\.id) == ["b"], "a mark of a newer request says it, too")
    }

    /// The app under a step answers one question after the other, so a look for a mark would slow the step down.
    @Test func aLookWaitsWhileAStepReadsAndHappens() {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock), server = HostileServer()
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: server, clock: clock,
            destination: "test", marks: finder)
        session.connect()
        session.submit("Please start")
        server.task()
        finder.holds = []
        server.click("a", on: "Bar")
        clock.advance(by: 2000)
        #expect(server.statuses("a") == ["done"])
        #expect(finder.holds.first == true && finder.holds.last == false && finder.holds.filter { $0 }.count >= 2, "once to read, and once to press")
        server.click("b", on: "Bar")
        session.stop()
        #expect(finder.holds.last == false, "nothing is held after a stop")
    }

    @Test func theAnswerNamesWhatIsMarkedInOrder() throws {
        for (index, name) in ["View", "View", "Appearance."].enumerated() {
            try draw("\(index)", name)
            finder.finds[index].reply(here)
        }
        #expect(keeper.answer == "Here: View, then Appearance.")
        try draw("n", "Look at this", kind: "note")
        #expect(finder.finds.last?.wish.isForControl == false && keeper.answer == "Here: View, then Appearance.")
        try draw("d", display: 2)
        #expect(finder.finds.count == 4)
    }

    @Test(arguments: [
        ("Save", "Save", NameFit.whole), ("Save", "the SAVE button", .whole), ("Save As…", "Save as", .whole), ("Save", "Save As…", .partly), ("Send", "Save", .no),
        ("OK", "Look here", .no), ("Button", "The button", .no), ("OK", "Click OK", .whole), ("Tab", "Click this tab bar", .no), ("+", "+", .whole), ("+", "-", .no), ("", "Save", .no), ("Über uns", "über uns", .whole),
        ("Weekly report", "Open Weekly report from Monday", .partly), ("art", "Start", .no),
    ]) func namesFit(_ label: String, _ words: String, _ fit: NameFit) {
        #expect(NameFit.of(label, in: words) == fit)
    }
}
