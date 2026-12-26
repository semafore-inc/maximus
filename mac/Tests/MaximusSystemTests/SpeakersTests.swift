import CoreAudio
import Testing

@testable import MaximusSystem

/// What macOS says about made-up devices. Nothing here asks the real ones.
struct SpeakersTests {
    private let speaker = Speakers.Output(id: 1, isRunning: true, isHeadphones: false)
    private let headphones = Speakers.Output(id: 2, isRunning: true, isHeadphones: true)
    private func off(_ output: Speakers.Output) -> Speakers.Output { .init(id: output.id, isRunning: false, isHeadphones: output.isHeadphones) }
    private func isAloud(_ outputs: [Speakers.Output]?, _ playing: [AudioObjectID]?) -> Bool { Speakers.isAloud(outputs: outputs) { playing } }

    @Test func onlyWhatOthersCanHearIsAloud() {
        #expect(isAloud([speaker, off(headphones)], [1]))
        #expect(!isAloud([off(speaker), headphones], [2]))
        #expect(isAloud([speaker, headphones], [2, 1]), "one program for the person, and another one for the room")
        #expect(!isAloud([off(speaker)], []))
    }

    /// A headset or the app itself keeps a device running without any sound.
    @Test func aDeviceThatOnlyListensIsNotAloud() {
        #expect(!isAloud([speaker], []))
    }

    /// AirPlay plays on for about two seconds after the program is done.
    @Test func anOutputThatIsLateIsNeverQuiet() {
        #expect(isAloud([off(speaker), .init(id: 3, isRunning: false, isHeadphones: false, isLate: true)], []))
    }

    @Test func whatMacOSDoesNotSayCountsAsAloud() {
        #expect(isAloud(nil, []))
        #expect(isAloud([speaker], nil))
        #expect(isAloud([speaker], [AudioObjectID(kAudioObjectUnknown)]))
        #expect(isAloud([speaker], [7]), "a device that came a moment ago")
    }

    @Test func thePlayingProgramsAreOnlyAskedForIfItMatters() {
        #expect(!Speakers.isAloud(outputs: [off(speaker), headphones]) { Issue.record("asked"); return nil })
    }

    @Test func headphonesHaveToSayThatTheyAre() {
        #expect(Speakers.isHeadphones(terminals: [0x0301], source: Speakers.code("hdpn")), "in the socket of this Mac")
        #expect(Speakers.isHeadphones(terminals: [kAudioStreamTerminalTypeHeadphones], source: nil))
        #expect(Speakers.isHeadphones(terminals: [0x0302], source: 0) && Speakers.isHeadphones(terminals: [0x0402], source: nil))
        #expect(!Speakers.isHeadphones(terminals: [0x0301], source: Speakers.code("ispk")), "the speakers of this Mac")
        #expect(!Speakers.isHeadphones(terminals: [], source: nil) && !Speakers.isHeadphones(terminals: [0], source: nil))
        #expect(!Speakers.isHeadphones(terminals: [0x0302, 0x0301], source: nil), "both at once")
    }
}
