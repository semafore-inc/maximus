import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusUI

/// The question about a line for the lasting memory. It belongs to no step, so nothing that is known of one may touch it.
@MainActor struct MemoryCardTests {
    private final class Script: Core {
        var next: [[String: Any]] = []
        var question: [[String: Any]] = []
        var events: [String] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            events.append(eventJSON)
            let effects = eventJSON.contains(#""event":"target_checked""#) ? question : next
            next = []
            return String(decoding: try! JSONSerialization.data(withJSONObject: effects), as: UTF8.self)
        }
        var answers: [JSONValue] { events.compactMap { try? JSONValue(parsing: $0) }.filter { $0["event"] == "approval" } }
        var looks: Int { events.count { $0.contains(#""event":"target_checked""#) } }
    }

    private let core = Script(), model: AppModel, link: Snapshots.NoLink, clock: ManualClock
    private var session: Session { model.session }

    init() {
        (model, link, clock) = Snapshots.pretendServer(core: core, memory: Memory(Snapshots.FakeLines()))
        // Nobody can say yes to a card that is not there to be seen.
        model.bar(isShown: true)
    }

    private func askAboutAStep(_ approval: String = "s") {
        core.next = [["effect": "check_target", "id": "s1", "check": 1, "display": 1]]
        core.question = [[
            "effect": "approval_show", "approval": approval, "digest": "d", "summary": "Click “Send”?",
            "card": ["sentence": "Send “Hi” to Mom?", "lines": [], "about": "same"], "details": [],
        ]]
        link.onEvent?(.say([:]))
        clock.advance(by: 10)
    }
    private func askAboutALine(_ line: String = "Mom is Mama in WhatsApp") {
        let rows = [["name": "Remember", "value": line]]
        core.next = [[
            "effect": "approval_show", "approval": "m", "digest": "m1", "kind": "memory", "summary": "Remember this?", "details": rows,
            "card": ["sentence": "Remember this?", "lines": rows, "about": "m1"],
        ]]
        link.onEvent?(.keep([:]))
    }
    private func hide(_ approval: String) {
        core.next = [["effect": "approval_hide", "approval": approval]]
        link.onEvent?(.say([:]))
    }
    private func settle() { clock.advance(by: 700) }

    @Test func itShowsTheWholeLine() throws {
        let line = String(repeating: "é", count: 160)
        askAboutALine(line)
        let card = try #require(session.approval)
        #expect(card.isAboutMemory && card.lines.map(\.value) == [line])
        #expect(card.spoken == "Remember this? Remember: \(line)")
    }

    @Test func aYesWaitsUntilItCouldBeRead() {
        askAboutALine()
        model.submitField()
        #expect(core.answers.isEmpty)
        settle()
        model.submitField()
        #expect(core.answers == [["event": "approval", "approval": "m", "digest": "m1", "yes": true]])
    }

    @Test(arguments: [("yes", true), ("remember it", true), ("no", false)]) func itCanBeAnsweredInWords(_ words: String, _ yes: Bool) {
        askAboutALine()
        settle()
        model.fieldText = words
        model.submitField()
        #expect(core.answers.map { $0["yes"] } == [.bool(yes)] && model.fieldText.isEmpty)
    }

    /// There is no control behind it that could change.
    @Test func nothingIsReadForIt() {
        askAboutAStep()
        settle()
        hide("s")
        let before = core.looks
        askAboutALine()
        clock.advance(by: 5000)
        #expect(core.looks == before && session.approval?.isAboutMemory == true)
    }

    /// The question about the step looks the same as before, but it was not there. A press can be meant for the other card.
    @Test func theSameStepWaitsAgainAfterIt() {
        askAboutAStep()
        settle()
        #expect(session.canSayYes)
        askAboutALine()
        #expect(!session.canSayYes)
        settle()
        askAboutAStep("s2")
        #expect(!session.canSayYes && session.approval?.id == "s2")
        model.submitField()
        #expect(core.answers.isEmpty)
        settle()
        #expect(session.canSayYes)
    }

    @Test func aYesToItIsNoYesToTheStep() {
        askAboutAStep()
        settle()
        hide("s")
        askAboutALine()
        settle()
        model.submitField()
        hide("m")
        askAboutAStep("s2")
        #expect(!session.approvalChanged, "nobody said yes to this step")
        #expect(core.answers.count == 1)
    }

    @Test func aStepIsNoLine() {
        askAboutAStep()
        #expect(session.approval?.isAboutMemory == false)
    }

    @Test func undoIsInTheBarAndDeletingReachesTheCore() {
        #expect(model.memory?.lines == [])
        core.next = [["effect": "keep", "id": "k1", "text": "Mom is Mama in WhatsApp"]]
        link.onEvent?(.keep([:]))
        #expect(session.remembered?.words == "Remembered: Mom is Mama in WhatsApp")
        session.forgot(model.memory?.remove("Mom is Mama in WhatsApp") ?? [])
        #expect(session.remembered == nil && core.events.last?.contains(#""event":"kept""#) == true)
    }
}
