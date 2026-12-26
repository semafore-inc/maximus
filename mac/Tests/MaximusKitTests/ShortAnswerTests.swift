import Testing

@testable import MaximusKit

struct ShortAnswerTests {
    private let card = "Click \"Send\" in Mail?"

    @Test(arguments: [
        "yes", "Yes.", "yeah", "yep", "OK", "okay!", "sure", "go ahead", "do it", "Yes, send it.", "yes yes", "yes please", "ok, go ahead", "Send it",
        "yes, do it now", "that’s fine", "Please do", "of course", "um, yes",
    ])
    func aPlainYes(_ words: String) { #expect(ShortAnswer(words, to: card) == .yes) }

    /// Until it is measured what the recogniser makes of the others.
    @Test(arguments: [("yes", true), ("Yeah.", true), ("yep", true), ("yes, go ahead", true), ("ok", false), ("sure", false), ("go ahead", false), ("send it", false)])
    func aSpokenYesNeedsAClearWord(_ words: String, _ counts: Bool) {
        #expect(ShortAnswer(words, to: card, isSpoken: true) == (counts ? .yes : .other))
        #expect(ShortAnswer(words, to: card) == .yes, "typed, it is certain")
    }

    @Test(arguments: ["no", "No!", "nope", "stop", "don't", "don’t", "do not", "do not send it", "wait", "no, stop", "please don't", "hold on"])
    func aPlainNo(_ words: String) { #expect(ShortAnswer(words, to: card) == .no(goesOn: false)) }

    @Test(arguments: ["no, make it five o'clock", "wait, the other one", "yes no send the second one instead", "don't use blue"])
    func aNoWithMoreIsAlsoARequest(_ words: String) { #expect(ShortAnswer(words, to: card) == .no(goesOn: true)) }

    @Test(arguments: [
        "yes, but change the time", "ok so what is this", "yesterday", "what does yes mean", "delete it", "yes, delete it", "send", "go", "please", "now",
        "yes and also tell Anna", "is it ok", "do", "", "thank you", "thanks", "um", "thank you Maximus",
    ])
    func anythingElseIsNeverAYes(_ words: String) { #expect(ShortAnswer(words, to: card) == .other) }

    /// The card says what goes out, and those words are no answers.
    @Test func onlyTheActionOfTheCardIsAnAnswer() {
        let card = "Send “Call it off, buy that and delete it” to Mom in WhatsApp?"
        #expect(ShortAnswer("send it", to: card) == .yes && ShortAnswer("Yes, send that", to: card, isSpoken: true) == .yes)
        for words in ["call it", "buy that", "delete it", "yes, delete it"] { #expect(ShortAnswer(words, to: card) == .other) }
        #expect(ShortAnswer("buy it", to: "Click “Buy now” in Safari?") == .yes)
    }

    /// The recogniser changes its mind about the first word or two, so those decide nothing yet.
    @Test func itIsKnownEarlyThatALongerSentenceIsNoAnswer() {
        #expect(!ShortAnswer.isSurelyMore("yet", than: card) && !ShortAnswer.isSurelyMore("yes but", than: card))
        #expect(!ShortAnswer.isSurelyMore("yes please go ahead", than: card))
        #expect(ShortAnswer.isSurelyMore("yes but change", than: card))
    }
}
