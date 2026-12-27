import MaximusDemo
import Testing

@testable import MaximusKit

/// How the core learns that the end of a sentence was not understood. The end of speech itself never waits for that.
@MainActor struct SentenceEndTests {
    private let core = Recorder(), rig: Rig

    init() {
        rig = Rig(core)
        rig.session.setMicrophone(on: true)
    }

    private func say(_ words: String?, sentence: UInt64 = 1) {
        rig.server.onEvent?(.speech(.started, text: ""))
        if let words { rig.server.onEvent?(.speech(.partial, text: words, sentence: sentence)) }
    }
    private func end() { rig.server.onEvent?(.speech(.ended, text: "")) }
    private func over(_ sentence: UInt64 = 1, isCut: Bool) { rig.server.onEvent?(.sentenceOver(sentence, isCut: isCut)) }
    /// Without the beginnings and the words.
    private var told: [JSONValue] {
        core.events.filter { $0["event"] == "speech" && ["ended", "complete"].contains($0["state"]?.string) }
    }
    private let unsure: JSONValue = ["event": "speech", "state": "ended", "unsure": true]

    @Test(arguments: [true, false]) func theEndIsToldAtOnceAndTheRestLater(_ isCut: Bool) {
        say("do not")
        end()
        #expect(told == [unsure])
        over(isCut: isCut)
        #expect(told == [unsure, ["event": "speech", "state": "complete", "cut": .bool(isCut)]])
        over(isCut: false)
        #expect(told.count == 2, "once for each sentence")
    }

    @Test func whatIsKnownBeforeTheEndNeedsNoSecondMessage() {
        say("do not")
        over(isCut: true)
        end()
        say("make it five", sentence: 2)
        over(2, isCut: false)
        end()
        #expect(told == [["event": "speech", "state": "ended", "cut": true], ["event": "speech", "state": "ended"]])
    }

    /// Such as a cough, or a server without a recogniser. Nothing would ever follow, so nothing may wait for it.
    @Test func withoutWordsTheAppPromisesNothing() {
        say(nil)
        end()
        #expect(told == [["event": "speech", "state": "ended"]])
        over(isCut: true)
        #expect(told.last == ["event": "speech", "state": "complete", "cut": true], "but a missing end always counts")
    }

    @Test func newsAboutTheSentenceBeforeComesThroughWhileSomebodySpeaks() {
        say("do not")
        end()
        say("and then", sentence: 2)
        over(1, isCut: true)
        #expect(told.last == ["event": "speech", "state": "complete", "cut": true])
        end()
        #expect(told.last == unsure, "the second one is open")
    }

    /// "It was whole" is about the first sentence, and must not let anything go that waits for the second.
    @Test func aLateGoodEndSaysNothingAboutTheNextSentence() {
        say("one")
        end()
        say("two", sentence: 2)
        end()
        over(1, isCut: false)
        #expect(told == [unsure, unsure])
        over(2, isCut: true)
        #expect(told.last == ["event": "speech", "state": "complete", "cut": true])
    }

    @Test func afterStopNothingMoreIsSaidAboutAWholeSentence() {
        say("one")
        end()
        rig.session.stop()
        over(isCut: false)
        #expect(told == [unsure])
    }

    @Test func aSentenceOfTheNextConnectionSaysNothingAboutOneFromBefore() {
        say("do not")
        end()
        rig.server.onEvent?(.connection(up: false))
        rig.server.onEvent?(.connection(up: true))
        over(isCut: false)
        #expect(told == [unsure])
    }

    /// With the real core, from the microphone to the button.
    @Test(arguments: [true, false]) func afterABrokenOffSentenceSendAsks(_ byTheApp: Bool) {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.world.press("tab-Draft")
        rig.world.set("priya@example.com", for: "to")
        rig.server.onEvent?(.speech(.started, text: ""))
        rig.server.onEvent?(.speech(.partial, text: "do not", sentence: 1))
        if byTheApp {
            rig.session.setMicrophone(on: false)
        } else {
            rig.server.onEvent?(.speech(.ended, text: ""))
            rig.server.onEvent?(.sentenceOver(1, isCut: true))
        }
        rig.server.task(ask: 2)
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 50_000)
        #expect(rig.session.approval != nil && rig.world.sentTo.isEmpty)
    }

    @Test func whatTheAppBrokeOffIsCutAtOnce() {
        say("do not")
        rig.session.setMicrophone(on: false)
        over(isCut: false)
        #expect(told == [["event": "speech", "state": "ended", "cut": true]])
    }
}
