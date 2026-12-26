import MaximusKit
import Testing

/// What the person reads about their voice must be true, whoever turns it into text.
@Suite struct HeardHereTests {
    @Test func onlyAFinishedDownloadKeepsTheSoundHere() {
        #expect(HeardHere(.ready) == .everything)
        for state in [.missing(left: 1, of: 2), .loading(done: 1, of: 2), .checking, .failed(.damaged, left: 1)] as [HearingFilesState] {
            #expect(HeardHere(state) == .later)
        }
        #expect(HeardHere(.impossible) == .never && HeardHere(nil) == .never)
    }

    /// They were told that the sound never leaves this Mac. A broken file changes nothing about that.
    @Test func whoeverHadTheDownloadKeepsTheSound() {
        for state in [nil, .impossible, .missing(left: 1, of: 2), .loading(done: 1, of: 2), .checking, .failed(.damaged, left: 1)] as [HearingFilesState?] {
            #expect(HeardHere(state, staysHere: true) == .notNow)
        }
        #expect(HeardHere(.ready, staysHere: true) == .everything)
        #expect(HeardHere.allCases.filter(\.keepsSound) == [.everything, .notNow])
    }

    @Test func whileItIsNotReadyItSaysThatTheMicrophoneIsOff() throws {
        let here = HeardHere.notNow
        #expect(here.inUse == "Does not leave your Mac" && here.inUseText.contains("the microphone is off"))
        #expect(here.sentTitle.hasSuffix("as text") && here.sentText.contains("stays off"))
        #expect(here.staysHere != nil && !here.everythingSent.contains("voice"))
        #expect(here.cannotHear.count <= 60 && !here.cannotHear.contains("server"))
        #expect(HeardHere.allCases.filter { $0.sendsSoundInstead != nil } == [.notNow])
    }

    @Test(arguments: [HeardHere.later, .never]) func whileSoundLeavesItSaysSoEverywhere(here: HeardHere) {
        #expect(here.sentTitle.hasSuffix("as sound") && here.staysHere == nil)
        #expect(here.everythingSent == "your screen, voice and requests")
        #expect(here.inUse.hasSuffix("as sound") && here.inUseText.contains("goes to your server"))
    }

    @Test func whenOnlyTextLeavesItSaysSoEverywhere() throws {
        let here = HeardHere.everything
        #expect(here.sentTitle.hasSuffix("as text") && here.sentText.hasPrefix("Your Mac turns it into text itself."))
        #expect(try #require(here.staysHere).contains("Only the text"))
        #expect(!here.everythingSent.contains("voice") && here.everythingSent.contains("as text"))
        #expect(here.inUse.hasSuffix("as text only") && here.inUseText.contains("The sound never leaves it"))
    }

    @Test(arguments: HeardHere.allCases) func allSayHowToTurnItOff(here: HeardHere) {
        #expect(here.sentText.contains("“Mic on”") && here.sentText.contains("turns it off"))
        #expect(here.everythingSentFirst.hasPrefix("Your screen") && here.everythingSentFirst.dropFirst() == here.everythingSent.dropFirst())
    }

    /// What the person can do about it differs. Nobody is sent to a download that their Mac cannot use.
    @Test func ifNobodyHearsItSaysWhatHelps() {
        #expect(HeardHere.later.cannotHear.contains("download for speech"))
        #expect(HeardHere.never.cannotHear.contains("newer Mac") && !HeardHere.never.cannotHear.contains("download"))
        #expect(!HeardHere.everything.cannotHear.contains("download"))
        for here in HeardHere.allCases { #expect(here.cannotHear.contains("please type")) }
    }
}
