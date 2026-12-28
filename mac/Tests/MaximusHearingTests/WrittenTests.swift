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

/// A word began where its sound did, not a fixed time before it was written down.
struct WordTimeTests {
    /// - Parameter loud: from which second to which somebody speaks.
    private func sound(_ loud: [ClosedRange<Double>], seconds: Double) -> [Float] {
        (0..<Int(seconds * 16_000)).map { n in
            let isLoud = loud.contains { $0.contains(Double(n) / 16_000) }
            return (n.isMultiple(of: 2) ? 1 : -1) * (isLoud ? 0.2 : 0.001)
        }
    }

    private func begins(_ loud: [ClosedRange<Double>], _ events: [(String, Double)]) -> [Double] {
        var written = Written()
        written.hear(sound(loud, seconds: 4))
        for (text, at) in events {
            _ = written.take(["type": "conversation.item.input_audio_transcription.delta", "delta": text, "audio_processed": at])
        }
        return written.heard.words.map { ($0.begin * 100).rounded() / 100 }
    }

    /// "Move this", a pause, "here". The recogniser is slower with the second word than with the first.
    @Test func aWordAfterAPauseBeginsWhereItsSoundDoes() {
        #expect(begins([0.5...0.8, 2.0...2.3], [("this", 1.2), (" here", 2.9)]) == [0.5, 2.0])
    }

    @Test func withoutAPauseAWordBeginsWhereTheOneBeforeEnded() {
        #expect(begins([0.5...1.7], [("make", 1.0), (" this", 1.3), (" blue", 1.6)]) == [0.5, 0.8, 1.1])
    }

    @Test func wordsThatAreWrittenDownTogetherShareTheTime() {
        #expect(begins([0.5...1.3], [("make this", 1.5)]) == [0.5, 0.9])
        #expect(begins([0.5...0.8, 2.0...2.6], [("move", 1.0), (" over here", 2.8)]) == [0.5, 2.0, 2.3])
    }

    /// The sound came in pieces of any length, as from a microphone.
    @Test func thePiecesOfTheSoundCanHaveAnyLength() {
        var written = Written()
        let all = sound([1.0...1.4], seconds: 2)
        for start in stride(from: 0, to: all.count, by: 517) { written.hear(Array(all[start..<min(start + 517, all.count)])) }
        _ = written.take(["type": "conversation.item.input_audio_transcription.delta", "delta": "here", "audio_processed": 1.9])
        #expect(written.heard.words.map(\.begin) == [1.0])
    }

    /// Somebody speaks too softly for the sound to say anything. Then the old estimate stands.
    @Test func whereTheSoundSaysNothingTheWordIsPlacedAsBefore() {
        #expect(begins([], [("here", 2.0)]) == [1.55])
    }

    @Test func aClickInsideAPauseIsNoWord() {
        #expect(begins([0.5...0.8, 1.5...1.51, 2.0...2.3], [("this", 1.0), (" here", 2.6)]) == [0.5, 2.0])
    }
}
