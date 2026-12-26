import MaximusKit
import Testing

/// What the person reads about their voice must be true, whatever this Mac turns into text itself.
@Suite struct HeardHereTests {
    @Test func whileRequestsLeaveAsSoundNothingElseIsSaid() {
        let here = HeardHere.answers
        #expect(here.sentTitle == "What you say" && here.staysHere == nil)
        #expect(!here.sentText.contains("text") && here.everythingSent == "your screen, voice and requests")
    }

    @Test func whenOnlyTextLeavesItSaysSoEverywhere() throws {
        let here = HeardHere.everything
        #expect(here.sentTitle.hasSuffix("as text") && here.sentText.hasPrefix("Your Mac turns it into text itself."))
        #expect(try #require(here.staysHere).contains("Only the text"))
        #expect(!here.everythingSent.contains("voice") && here.everythingSent.contains("as text"))
    }

    @Test(arguments: HeardHere.allCases) func bothSayHowToTurnItOff(here: HeardHere) {
        #expect(here.sentText.contains("“Mic on”") && here.sentText.contains("turns it off"))
        #expect(here.everythingSentFirst.hasPrefix("Your screen") && here.everythingSentFirst.dropFirst() == here.everythingSent.dropFirst())
    }
}
