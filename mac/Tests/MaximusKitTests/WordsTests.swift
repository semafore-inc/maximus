import Foundation
import Testing

@testable import MaximusKit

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

    @Test func theCoresWordsAreShownWhateverTheState() {
        for state in BarState.allCases where state != .offline { #expect(words(state, text: "Look here").headline == "Look here") }
        #expect(words(.idle, mic: .on, text: "Look here").headline == "Look here")
        #expect(words(.listening, transcript: "what is", text: "Look here").headline == "what is")
    }

    /// It stands on one line. An answer can have 2000 characters, and the row below the bar shows all of them.
    /// In the words of the contract.
    @Test func theBarSaysWhatTheServerWaitsFor() {
        func bar(_ link: LinkState) -> BarWords {
            BarWords(state: .offline, text: "", transcript: "", microphone: .off, approval: nil, link: link)
        }
        let waits: [(ServerWait, String)] = [
            (.starting(minutes: nil), "Maximus is starting. This can take a while"), (.starting(minutes: 1), "Maximus is starting. About a minute left"),
            (.starting(minutes: 42), "Maximus is starting. About 42 minutes left"), (.full, "All places are taken. Maximus keeps trying"),
            (.held(isLong: false), "Waiting for Semafore. If Maximus has to start there, this can take up to 2 minutes"),
            (.held(isLong: true), "Still waiting for Semafore. This can take a while"),
            (.busy, "The Maximus server has too much to do at the moment. Maximus keeps trying"),
            (.cannotStart, "The Maximus server cannot start. Please tell whoever runs it"),
        ]
        for (wait, words) in waits {
            #expect(bar(.waiting(wait)).headline == words && LinkState.waiting(wait).words == words)
            #expect(bar(.waiting(wait)).buttons == [.stop, .settings] && bar(.waiting(wait)).icon == "hourglass")
        }
        #expect(bar(.moving) == bar(.resting) && bar(.moving).state == "Ready")
    }

    /// The shortest limit wins. A request has to outlive a call that dies without a word, and the app has to wait longer than that call.
    @MainActor @Test func theLimitsOfAStartFitTogether() throws {
        #expect(ServerWait.longestHoldMs + 20_000 <= Session.freshMs && ServerWait.promisedMs < ServerWait.longestHoldMs)
        #expect(try #require(ServerWait.held(isLong: false).patienceMs) > ServerWait.longestHoldMs)
    }

    @Test func aLongHeadlineIsCut() {
        #expect(words(.working, text: String(repeating: "a", count: 2000)).headline.count == 300)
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
        #expect(store.load().microphoneOn, "whoever never pressed the button is heard")
        #expect(store.load().destination == .notChosen)
        var settings = AppSettings()
        settings.destination = .server(address: "my-server.local")
        store.save(settings)
        #expect(store.load() == settings)
        let old = try JSONDecoder().decode(AppSettings.self, from: Data(#"{"instructions":"Be brief","actionSpeed":"warp","useThisComputer":false}"#.utf8))
        #expect(old.microphoneOn, "a file of an older version, with a switch that is gone")
        #expect(old.instructions == "Be brief")
        #expect(old.actionSpeed == .balanced)
    }

    @Test @MainActor func aLaunchArgumentChangesNothing() throws {
        let name = "maximus-tests-\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        var off = AppSettings()
        off.microphoneOn = false
        SavedSettings(defaults).save(off)
        #expect(!SavedSettings(defaults).load().microphoneOn)
        #expect(SavedSettings(defaults, launchArguments: ["settings": Data()]).load().microphoneOn)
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

/// The Rust core has no separate effect for an answer: it puts the words on the bar.
@MainActor struct AnswerTests {
    let rig = Rig()

    private func say(_ text: String) {
        rig.server.onEvent?(.say(["v": 1, "epoch": 1, "task": "t", "text": .string(text)]))
    }

    private func task(_ state: String, ask: Int, rev: Int) { rig.server.task(rev: rev, ask: ask, state: state) }

    @Test(arguments: [true, false]) func anAnswerIsShownBeforeOrAfterTheWorkIsDone(sayFirst: Bool) {
        task("working", ask: 1, rev: 1)
        if sayFirst { say("Bookings rose") }
        task("done", ask: 1, rev: 1)
        if !sayFirst { say("Bookings rose") }
        #expect(rig.session.bar == .idle && rig.session.reply == "Bookings rose")
        rig.session.clearReply()
        #expect(rig.session.reply.isEmpty)
    }

    /// Until then it was only on the working bar, so the person may not have had it.
    @Test func anAnswerThatWasNeverShownIsNotOld() {
        task("working", ask: 1, rev: 1)
        say("The total is 42")
        rig.session.submit("Thanks")
        #expect(rig.session.reply.isEmpty)
        task("done", ask: 2, rev: 1)
        #expect(rig.session.bar == .idle && rig.session.reply == "The total is 42")
    }

    @Test func theSameAnswerToAnotherRequestIsNew() {
        task("working", ask: 1, rev: 1)
        task("done", ask: 1, rev: 1)
        say("Bookings rose")
        rig.session.submit("And now?")
        #expect(rig.session.reply.isEmpty)
        say("Bookings rose")
        #expect(rig.session.reply == "Bookings rose", "said again, even if nothing else happened")
        rig.session.submit("And now?")
        task("working", ask: 3, rev: 2)
        say("Bookings rose")
        task("done", ask: 3, rev: 2)
        #expect(rig.session.reply == "Bookings rose")
    }

    @Test(arguments: [true, false]) func anOldAnswerDoesNotComeBackWithTheConnection(asksAgain: Bool) {
        task("working", ask: 1, rev: 1)
        task("done", ask: 1, rev: 1)
        say("Bookings rose")
        #expect(rig.session.reply == "Bookings rose")
        rig.server.onEvent?(.connection(up: false))
        if asksAgain { rig.session.submit("Something else") } else { rig.session.clearReply() }
        rig.server.onEvent?(.connection(up: true))
        #expect(rig.session.bar == .idle && rig.session.reply.isEmpty)
        rig.server.onEvent?(.ready(["v": 1, "resumed": false]))
        #expect(rig.session.reply != "Bookings rose")
    }
}
