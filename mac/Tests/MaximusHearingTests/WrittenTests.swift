import MaximusKit
import Testing

@testable import MaximusHearing

struct WrittenTests {
    private func written(_ events: [(String, String, Double?)]) -> Written {
        var written = Written()
        for (kind, text, at) in events {
            var event: [String: Any] = ["type": "conversation.item.input_audio_transcription.\(kind)", kind == "delta" ? "delta" : "transcript": text]
            event["audio_processed"] = at
            _ = written.take(event)
        }
        return written
    }

    private func begins(_ written: Written) -> [String] {
        written.heard.words.map { "\($0.text) \((($0.begin + Written.behind) * 100).rounded() / 100)" }
    }

    @Test func eachWordHasTheTimeWhenItBegan() {
        let written = written([("delta", "make", 0.5), ("delta", " th", 1), ("delta", "is one", 1.5), ("completed", "Make this one blue.", 2)])
        #expect(written.text == "Make this one blue.")
        #expect(begins(written) == ["Make 0.5", "this 1.0", "one 1.5", "blue. 2.0"])
        #expect(self.written([("delta", "yes", 0.2)]).heard.words.first?.begin == 0)
    }

    /// "Twenty five" becomes "25", and "this" still belongs to where the hand was then.
    @Test func aWordKeepsItsTimeWhenWordsBeforeItChange() {
        let written = written([("delta", "make twenty five", 1), ("delta", " this", 2.5), ("completed", "Make 25 this.", 3)])
        #expect(begins(written) == ["Make 1.0", "25 1.0", "this. 2.5"])
        let more = self.written([("delta", "make this", 1), ("delta", " blue", 2), ("completed", "Make all of this blue.", 3)])
        #expect(begins(more) == ["Make 1.0", "all 1.0", "of 1.0", "this 1.0", "blue. 2.0"])
    }

    @Test func noWordHasATimeIfOneOfThemHasNone() {
        #expect(written([("delta", "make", nil), ("delta", " this", 1)]).heard == HeardWords("make this"))
    }

    @Test func thePartsBetweenPausesAreOneSentence() {
        let written = written([("delta", "no", 0.5), ("completed", "No.", 1), ("delta", "wait", 3), ("delta", " stop", 4)])
        #expect(written.text == "No. wait stop")
        #expect(begins(written) == ["No. 0.5", "wait 3.0", "stop 4.0"])
        #expect(self.written([("delta", "yes", 1), ("completed", "", 2)]).heard == HeardWords(""))
    }

    /// While a person speaks, each piece only adds to the text, even if it looks like what is there already.
    @Test func aPieceThatRepeatsTheBeginningIsStillAPiece() {
        #expect(written([("delta", "1.", 0.5), ("delta", "1 million", 1)]).text == "1.1 million")
        #expect(written([("delta", "no", 0.5), ("delta", "no", 1)]).text == "nono")
        #expect(written([("delta", "no", 0.5), ("delta", " no", 1)]).text == "no no")
    }

    /// The program takes the mark of a language out of the text, and the space before it. Then it says the whole part again.
    @Test func thePartThatComesAgainWithoutItsSpaceIsNotDoubled() {
        #expect(written([("delta", "make this ", 0.5), ("delta", "make this blue", 1)]).text == "make this blue")
    }
}
