import Testing

@testable import MaximusKit

/// What the bar offers after a request that the server gave up, and how a question with many warnings is laid out.
struct NotFinishedTests {
    private let asked = "Put the garden party into my calendar for Saturday at three"
    private let said = "I opened the calendar, but couldn't find Saturday's event"

    private var worked: Trail {
        var trail = Trail()
        trail.proposed(["id": "a1", "kind": "click", "target": ["label": "Calendar"]])
        trail.ended(["id": "a1", "status": "done"])
        return trail
    }

    @Test func itSaysWhatTheServerSaid() {
        #expect(NotFinished(asked: asked, reply: said, canSend: true).message == said)
        #expect(NotFinished(asked: asked, reply: said, after: worked, canSend: true).message == said, "the server saw the screen")
    }

    /// The core knows which steps ran and how the last one ended.
    @Test func withoutAWordOfTheServerItSaysWhatTheStepsCameTo() {
        #expect(NotFinished(asked: asked, reply: "  ", canSend: true).message == Trail().sentence)
        #expect(NotFinished(asked: asked, reply: "", after: worked, canSend: true).message == "I clicked “Calendar”, but could not finish the rest")
    }

    @Test func everythingIsOfferedWhenItCanWork() {
        #expect(NotFinished(asked: asked, reply: said, canSend: true).offers == [.goOn, .showMe, .again])
        #expect(NotFinished(asked: asked, reply: "", after: worked, canSend: true).offers == [.goOn, .showMe, .again])
    }

    /// Nothing was done, so there is nowhere to go on from.
    @Test func withoutAWordOrAStepThereIsNothingToContinue() {
        #expect(NotFinished(asked: asked, reply: "", canSend: true).offers == [.showMe, .again])
    }

    /// The words go back into the field, which needs no server.
    @Test func withoutAServerOnlyTryAgainIsLeft() {
        let offline = NotFinished(asked: asked, reply: said, canSend: false)
        #expect(offline.offers == [.again] && !offline.canSend)
        #expect(offline.help(.again).contains("field") && NotFinished(asked: asked, reply: said, canSend: true).help(.again).contains("from the start"))
        let begun = NotFinished(asked: asked, reply: said, after: worked, canSend: true).help(.again)
        #expect(begun.contains("what is left") && !begun.contains("from the start"), "something was done")
    }

    @Test func eachOfferHasWordsAndSaysWhatItDoes() {
        #expect(NextTry.allCases.map(\.words) == ["Continue", "Show me where", "Try again"])
        for offer in NextTry.allCases { #expect(!offer.help.isEmpty && offer.help != offer.words) }
    }

    @Test func whatIsSentNamesTheRequest() throws {
        let goOn = try #require(NextTry.goOn.request(for: asked)), show = try #require(NextTry.showMe.request(for: asked))
        #expect(goOn.contains(asked) && goOn.lowercased().contains("go on from"))
        #expect(show.contains(asked) && show.hasPrefix("Show me where") && show.contains("do not click or type"))
        #expect(NextTry.again.request(for: asked) == asked, "the same request, afresh")
    }

    // MARK: The lines of a question

    private func card(_ lines: [Detail]) -> [CardLine] { Approval(id: "a", digest: "d", summary: "Send?", lines: lines, details: []).cardLines }

    @Test func aLineOfItsOwnStaysAsItIs() {
        #expect(card([Detail("Total", "$12.99"), Detail("Window", "Garden shop")]) == [CardLine("Total", "$12.99"), CardLine("Window", "Garden shop")])
        #expect(card([Detail("Total", "$12.99")]).allSatisfy { !$0.isCareful })
    }

    @Test func warningsAreMarked() {
        let lines = card([Detail("Not certain", "The whole command. Look at the window first"), Detail("Runs", "At once, because it ends the line")])
        #expect(lines.map(\.isCareful) == [true, false])
    }

    /// The core puts them into one line when there are more than fit. Each is easier to read by itself.
    @Test func warningsThatShareALineAreTakenApart() {
        let joined =
            "Not read: What this would affect. Look at the window first. Not certain: Whether this sends it, and to whom. Look at the window first. "
            + "Not certain: What is typed there already. Look at the window first. May send: Each of its 4 lines by itself"
        #expect(
            card([Detail("Careful", joined)]) == [
                CardLine("Not read", "What this would affect. Look at the window first"),
                CardLine("Not certain", "Whether this sends it, and to whom. Look at the window first"),
                CardLine("Not certain", "What is typed there already. Look at the window first"),
                CardLine("May send", "Each of its 4 lines by itself"),
            ])
        #expect(card([Detail("Careful", joined)]).allSatisfy { $0.isCareful })
    }

    @Test func aWarningWithoutANameKeepsTheCoresName() {
        #expect(
            card([Detail("Careful", "This may already have happened. Not read: what this would affect")]) == [
                CardLine("Careful", "This may already have happened"), CardLine("Not read", "what this would affect"),
            ])
        #expect(card([Detail("Careful", "3 signs in this text cannot be seen")]) == [CardLine("Careful", "3 signs in this text cannot be seen")])
    }

    /// Nothing that the core said is lost, whatever a page wrote into it.
    @Test func everyWordIsStillThere() {
        let odd = "Not certain: . Not read: a. b: c. May send: “Careful. Not read: x”"
        let words = card([Detail("Careful", odd)]).map { "\($0.name): \($0.value)" }.joined(separator: ". ")
        #expect(words == odd)
        #expect(card([Detail("Subject", "Not read: all")]) == [CardLine("Subject", "Not read: all")], "only the core's own line is taken apart")
    }
}
