import Testing

import MaximusDemo
@testable import MaximusKit

/// What the bar says while the server only shows, helps or watches, from `mode` in `maximus.task`.
struct RequestModeTests {
    private func task(_ mode: JSONValue?, _ title: String = "Working on it", state: String = "working", epoch: Double = 1, rev: Double = 1) -> JSONValue {
        let fields: [String: JSONValue] = [
            "v": 1, "epoch": .number(epoch), "task": "t", "rev": .number(rev), "ask": 1, "state": .string(state), "title": .string(title),
        ]
        return .object(fields.merging(mode.map { ["mode": $0] } ?? [:]) { $1 })
    }
    private func guiding(_ mode: JSONValue?, _ title: String, state: String = "working") -> Guiding { Guiding().after(task(mode, title, state: state), epoch: 1) }
    private func saying(_ text: String) -> JSONValue { ["v": 1, "epoch": 1, "task": "t", "ask": 1, "text": .string(text)] }
    private func bar(_ guiding: Guiding, text: String, state: BarState = .working, transcript: String = "", atPassword: Bool = false) -> BarWords {
        BarWords(
            state: state, text: text, transcript: transcript, microphone: .off, approval: nil, atPassword: atPassword, link: .connected, guiding: guiding)
    }

    // MARK: Reading the field

    @Test func eachModeIsRead() {
        #expect(guiding("show", "a").mode == .show && guiding("help", "a").mode == .help && guiding("watch", "a").mode == .watch)
    }

    /// An older server sends none, and a newer one may know more.
    @Test(arguments: [nil, "do", "teach", "", "SHOW", 3, true, .null, ["show"], ["mode": "show"]] as [JSONValue?])
    func anythingElseMeansThatItIsDone(_ field: JSONValue?) {
        let guiding = guiding(field, "Changing the chart to bars")
        #expect(guiding.mode == .carryOut)
        #expect(bar(guiding, text: "Changing the chart to bars").headline == "Changing the chart to bars")
    }

    // MARK: The one message of the bar

    @Test func showingSaysThatItOnlyShows() {
        let words = bar(guiding("show", "Where do I change the font"), text: "Where do I change the font")
        #expect(words.headline == "Showing you where…" && words.isGuiding && words.state == "Working" && words.buttons == [.talk, .stop])
        // What it has to say about the place is worth more.
        #expect(bar(guiding("show", "The font"), text: "It is under Format").headline == "It is under Format")
    }

    @Test func helpingSaysWhoseTurnItIs() {
        let waits = guiding("help", "Waiting: the menu is open")
        #expect(bar(waits, text: "Waiting: the menu is open").headline == "Your turn: the menu is open")
        // What the server just told them to do is clearer than what it looks for.
        let told = guiding("help", "Adding a chart").told(saying("Click Insert"), epoch: 1).after(task("help", "Waiting: the menu is open"), epoch: 1)
        #expect(bar(told, text: "Click Insert").headline == "Your turn: Click Insert")
        #expect(bar(told.after(task("help", "Waiting: the menu is open"), epoch: 1), text: "Click Insert").headline == "Your turn: Click Insert", "said again")
        let asks = guiding("help", "Adding a chart", state: "asking").told(saying("Tell me when it is open"), epoch: 1)
        #expect(bar(asks, text: "Tell me when it is open").headline == "Your turn: Tell me when it is open")
    }

    /// The core keeps the last words of the server, also when the next step comes without any.
    @Test func anInstructionEndsWithItsStep() {
        let first = guiding("help", "Adding a chart").told(saying("Click Insert"), epoch: 1).after(task("help", "Waiting: the menu is open"), epoch: 1)
        let second = first.after(task("help", "Waiting: the chart is there"), epoch: 1)
        #expect(bar(second, text: "Click Insert").headline == "Your turn: the chart is there")
        #expect(bar(first.after(task("help", "Waiting: the menu is open", rev: 2), epoch: 1), text: "Waiting: the menu is open").headline == "Your turn: the menu is open")
        #expect(first.told(["epoch": 2, "task": "t", "text": "Old"], epoch: 1) == first && first.told(["epoch": 1, "task": "u", "text": "Other"], epoch: 1) == first)
    }

    @Test func helpingIsNotTheirTurnWhileMaximusLooks() {
        let looks = guiding("help", "Help me add a chart")
        #expect(bar(looks, text: "Help me add a chart").headline == "Finding your next step…")
        #expect(bar(looks, text: "That worked").headline == "That worked")
    }

    @Test func watchingSaysWhatFor() {
        #expect(bar(guiding("watch", "Waiting: the download is finished"), text: "Waiting: the download is finished").headline == "Watching for: the download is finished")
        #expect(bar(guiding("watch", "Tell me when it is done"), text: "Tell me when it is done").headline == "Watching for what you asked about…")
        #expect(bar(guiding("watch", "Waiting: "), text: "Waiting: ").headline == "Watching for what you asked about…", "nothing after it")
    }

    /// Whoever is helped uses the mouse, and that is no reason to take the instruction away.
    @Test func theirOwnMouseDoesNotHideWhatTheyAreToDo() {
        let waits = guiding("help", "Waiting: the menu is open"), watches = guiding("watch", "Waiting: the mail is there")
        let paused = bar(waits, text: "You took over", state: .paused)
        #expect(paused.headline == "Your turn: the menu is open" && paused.buttons == [.resume, .stop])
        #expect(bar(waits.told(saying("Click Insert"), epoch: 1), text: "You took over", state: .paused).headline == "Your turn: Click Insert")
        #expect(bar(watches, text: "You took over", state: .paused).headline == "Watching for: the mail is there")
        #expect(bar(waits, text: "You took over", state: .paused, atPassword: true).headline == "Password field. This part is yours")
        #expect(bar(guiding("show", "The font"), text: "You took over", state: .paused).headline == "You're in control")
    }

    @Test func nothingElseOnTheBarIsReplaced() {
        let waits = guiding("help", "Waiting: the menu is open")
        #expect(bar(waits, text: "Waiting: the menu is open", transcript: "I opened it").headline == "I opened it")
        #expect(bar(waits, text: "Maximus cannot reach its server").headline == "Maximus cannot reach its server")
        #expect(bar(waits, text: "").headline == "Working", "a new request that the server has not taken up")
        #expect(bar(waits, text: "", state: .idle).headline == "Ask Maximus…")
        #expect(bar(waits, text: "Send it?", state: .review).headline == "Send it?")
    }

    @Test func aLongInstructionIsCutLikeEveryHeadline() {
        let long = guiding("help", "Waiting: the menu is open").told(saying(String(repeating: "a", count: 2000)), epoch: 1)
        #expect(bar(long, text: "a").headline.count == 300 && bar(long, text: "", state: .paused).headline.count == 300)
    }

    // MARK: Which message counts

    @Test func theNewestTaskDecides() {
        let shows = Guiding().after(task("show"), epoch: 1)
        #expect(shows.after(task(nil), epoch: 1).mode == .carryOut, "after okay, do it")
        #expect(shows.after(task("watch", epoch: 2), epoch: 1) == shows, "from before a stop")
        #expect(shows.after(task("help", state: "listening"), epoch: 1) == shows, "the server only hears something")
        let changed = shows.after(task("watch", rev: 3), epoch: 1)
        #expect(changed.mode == .watch && changed.after(task("show", rev: 2), epoch: 1) == changed, "late news")
        #expect(shows.after(["state": "working"], epoch: 1) == shows && shows.after(.null, epoch: 1) == shows)
    }

    /// Through the session and the core, as the server sends it.
    @MainActor @Test func theBarFollowsTheServer() {
        let rig = Rig()
        rig.server.onEvent?(.task(task("show", "Where is the ruler")))
        #expect(rig.session.bar == .working && rig.session.words.headline == "Showing you where…")
        rig.server.onEvent?(.task(task("help", "Waiting: the ruler shows")))
        #expect(rig.session.words.headline == "Your turn: the ruler shows")
        rig.server.onEvent?(.say(["v": 1, "epoch": 1, "task": "t", "ask": 1, "text": "Click View"]))
        #expect(rig.session.words.headline == "Your turn: Click View")
        rig.server.onEvent?(.task(task(nil, "Turning the ruler on", rev: 2)))
        #expect(!rig.session.words.isGuiding, "it is done for them now")
        rig.server.onEvent?(.task(task("watch", "Waiting: the ruler shows", rev: 3)))
        rig.server.onEvent?(.task(task("watch", "Ruler", state: "done", rev: 3)))
        #expect(rig.session.bar == .idle && !rig.session.words.isGuiding)
        rig.session.submit("Make it blue")
        #expect(!rig.session.words.isGuiding, "nothing of the last request is left")
    }
}
