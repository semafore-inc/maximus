import Foundation
import MaximusKit
import Testing

struct WordsTests {
    private func words(_ state: BarState, mic: MicrophoneState = .off, transcript: String = "", text: String = "") -> BarWords {
        BarWords(state: state, text: text, transcript: transcript, microphone: mic, approval: nil)
    }

    @Test(arguments: BarState.allCases) func everyStateHasAnIconAndWords(_ state: BarState) {
        let words = words(state)
        #expect(!words.icon.isEmpty && !words.state.isEmpty && !words.headline.isEmpty && !words.buttons.isEmpty)
    }

    @Test func statesCanBeToldApartWithoutColour() {
        #expect(Set(BarState.allCases.map { words($0).icon }).count == BarState.allCases.count)
        #expect(Set(BarState.allCases.map { words($0).state }).count == BarState.allCases.count)
    }

    @Test func buttonsFollowTheProductPage() {
        #expect(words(.idle).buttons == [.talk, .settings])
        #expect(words(.listening, mic: .on).buttons == [.mute, .stop])
        #expect(words(.working).buttons.contains(.stop))
        #expect(words(.review).buttons == [.review, .stop])
        #expect(words(.paused).buttons == [.resume, .stop])
        #expect(words(.offline).buttons == [.retry])
    }

    @Test func aMutedMicrophoneNeverLooksOn() {
        #expect(words(.listening, mic: .off).buttons.first == .talk)
        #expect(MicrophoneState.off.icon != MicrophoneState.on.icon)
        #expect(MicrophoneState.resting.words != MicrophoneState.on.words)
    }

    @Test func theBarSettlesInOneOfThreePlaces() {
        #expect(BarCorner.nearest(to: 100, in: 1500) == .left)
        #expect(BarCorner.nearest(to: 750, in: 1500) == .centre)
        #expect(BarCorner.nearest(to: 1400, in: 1500) == .right)
        #expect(BarCorner.left.moved(by: -1) == .left)
        #expect(BarCorner.centre.moved(by: 1) == .right)
    }

    @Test @MainActor func settingsSurviveAndOldFilesTakeDefaults() throws {
        let name = "maximus-tests-\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = SavedSettings(defaults)
        #expect(!store.load().useThisComputer, "the real computer is off until the person turns it on")
        #expect(store.load().destination == .notChosen)
        var settings = AppSettings()
        settings.destination = .server(address: "my-server.local")
        store.save(settings)
        #expect(store.load() == settings)
        let old = try JSONDecoder().decode(AppSettings.self, from: Data(#"{"instructions":"Be brief","actionSpeed":"warp"}"#.utf8))
        #expect(old.instructions == "Be brief")
        #expect(old.actionSpeed == .balanced)
    }

    @Test @MainActor func aLaunchArgumentTurnsNothingOn() throws {
        let name = "maximus-tests-\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        var on = AppSettings()
        on.useThisComputer = true
        SavedSettings(defaults).save(on)
        #expect(SavedSettings(defaults).load().useThisComputer)
        #expect(!SavedSettings(defaults, launchArguments: ["settings": Data()]).load().useThisComputer)
    }

    @Test func actionsAreCheckedWhenTheyArrive() throws {
        let base: [String: JSONValue] = ["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1]
        func action(_ fields: [String: JSONValue]) throws -> Action { try Action(.object(base.merging(fields) { $1 })) }
        #expect(try action(["kind": "click", "x": 1, "y": 2, "later": "field"]).point == ScreenPoint(x: 1, y: 2))
        #expect(throws: ContractError.unknownKind("shell")) { try action(["kind": "shell"]) }
        #expect(throws: ContractError.self) { try action(["kind": "click"]) }
        #expect(throws: ContractError.self) { try action(["kind": "click", "x": 1001, "y": 2]) }
        #expect(throws: ContractError.self) { try action(["kind": "key", "keys": []]) }
        #expect(throws: ContractError.self) { try action(["kind": "drag", "x": 1, "y": 2]) }
    }
}

/// The Rust core has no separate effect for an answer: it puts the words on the idle bar.
@MainActor struct AnswerTests {
    private final class AnsweringCore: Core {
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            eventJSON.contains("typed") ? #"[{"effect":"bar","state":"idle","text":"Bookings rose"}]"# : "[]"
        }
    }

    @Test func wordsOnAnIdleBarAreShownAsTheAnswer() {
        let rig = Rig(AnsweringCore())
        rig.session.submit("What happened?")
        #expect(rig.session.reply == "Bookings rose")
        rig.session.clearReply()
        #expect(rig.session.reply.isEmpty)
    }
}
