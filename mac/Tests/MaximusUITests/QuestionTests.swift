import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusUI

/// What happens around a question: when it begins again, and which keys answer it. The core only says what a test wants.
@MainActor struct QuestionTests {
    private final class Script: Core {
        var next: [[String: Any]] = []
        var question: [[String: Any]] = []
        var events: [String] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            events.append(eventJSON)
            // The question follows the look at the control.
            let effects = eventJSON.contains(#""event":"target_checked""#) ? question : next
            next = []
            return String(decoding: try! JSONSerialization.data(withJSONObject: effects), as: UTF8.self)
        }
        var answers: [Bool] { events.filter { $0.contains(#""event":"approval""#) }.map { $0.contains(#""yes":true"#) } }
    }

    @MainActor private struct Desk {
        let core = Script(), model: AppModel, link: Snapshots.NoLink, clock: ManualClock
        init() { (model, link, clock) = Snapshots.pretendServer(core: core) }

        func ask(_ digest: String, step: String = "s1", _ sentence: String = "Send “Hi” to Mom?", _ lines: [[String: String]] = [], about: String? = "same") {
            core.next = [["effect": "check_target", "id": step, "check": 1, "display": 1]]
            core.question = [
                ["effect": "bar", "state": "review", "text": ""],
                [
                    "effect": "approval_show", "approval": digest, "digest": digest, "summary": "Click “Send”?",
                    "card": ["sentence": sentence, "lines": lines, "about": about as Any? ?? NSNull()], "details": [["name": "Text", "value": digest]],
                ],
            ]
            link.onEvent?(.say([:]))
            clock.advance(by: 10)
        }
        func settle() { clock.advance(by: 700) }
    }

    @Test func theCardSaysWhatTheCoreSays() throws {
        let desk = Desk()
        desk.ask("d1", "Send “Hi” to Mom?", (1...5).map { ["name": "\($0)", "value": "x"] })
        let card = try #require(desk.model.session.approval)
        #expect(card.summary == "Send “Hi” to Mom?" && card.lines.map(\.name) == ["1", "2", "3"], "never more than three")
        #expect(desk.model.session.words.headline == card.summary)
    }

    /// Such as a chat that goes on. The yes is for the newest look all the same.
    @Test func aQuestionThatSaysTheSameDoesNotBeginAgain() {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        desk.ask("d2")
        #expect(session.approval?.digest == "d2" && session.canSayYes && !session.approvalChanged)
        desk.ask("d3", "Send “Hi” to Dad?")
        #expect(!session.canSayYes && session.approvalChanged)
        desk.settle()
        desk.ask("d4", "Send “Hi” to Dad?", [["name": "With it", "value": "taxes.pdf"]])
        #expect(!session.canSayYes && session.approvalChanged)
        desk.settle()
        desk.ask("d5", step: "s2", "Send “Hi” to Dad?", [["name": "With it", "value": "taxes.pdf"]])
        #expect(!session.canSayYes && !session.approvalChanged, "another step is another question")
    }

    /// Such as the end of a long message, which the sentence does not show.
    @Test(arguments: ["other", nil]) func aChangeThatTheWordsDoNotShowIsAChange(_ about: String?) {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        desk.ask("d2", about: about)
        #expect(!session.canSayYes && session.approvalChanged)
    }

    /// The core takes a question back when the window changes, and asks again after a new look.
    @Test(arguments: [(500, true), (5000, false)]) func aQuestionThatWasGoneForLongBeginsAgain(_ gone: UInt64, _ goesOn: Bool) {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        desk.core.next = [["effect": "approval_hide", "approval": "d1"]]
        desk.link.onEvent?(.say([:]))
        #expect(session.approval == nil)
        desk.clock.advance(by: gone)
        desk.ask("d2")
        #expect(session.canSayYes == goesOn && !session.approvalChanged)
    }

    /// The person has to see that the yes did not count.
    @Test func aQuestionThatComesAgainAfterAYesSaysSo() throws {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        session.answer(try #require(session.approval), yes: true)
        desk.ask("d2")
        #expect(session.approvalChanged && !session.canSayYes)
    }

    @Test func returnInTheEmptyFieldIsAYes() {
        let desk = Desk()
        desk.ask("d1")
        desk.model.submitField()
        #expect(desk.core.answers.isEmpty, "it was not there long enough to be seen")
        desk.settle()
        desk.model.fieldText = "What is this?"
        desk.model.submitField()
        #expect(desk.core.answers.isEmpty, "other words are for Maximus")
        desk.model.submitField()
        #expect(desk.core.answers == [true])
        #expect(!desk.model.session.log.joined().contains("Mom"), "a person may copy the list into a report")
    }

    /// The words on the card never promise what does not work now.
    @Test func theCardSaysHowItCanBeAnswered() {
        #expect(ApprovalCard.hint(hearsYes: true, returnIsYes: true) == "Say “yes” or press Return")
        #expect(ApprovalCard.hint(hearsYes: true, returnIsYes: false) == "Say “yes” or “no”")
        #expect(ApprovalCard.hint(hearsYes: false, returnIsYes: true) == "Return is yes, Escape is no")
        #expect(ApprovalCard.hint(hearsYes: false, returnIsYes: false) == nil)
    }

    @Test func escapeIsANoOnlyInTheBar() {
        let desk = Desk()
        desk.ask("d1")
        desk.model.escape()
        desk.model.fieldText = "Wait"
        desk.model.escape(isInBar: true)
        #expect(desk.core.answers.isEmpty)
        desk.model.fieldText = ""
        desk.model.escape(isInBar: true)
        #expect(desk.core.answers == [false], "at once, because a no harms nothing")
        #expect(desk.core.events.filter { $0.contains(#""event":"escape""#) }.count == 3, "twice still stops")
    }
}
