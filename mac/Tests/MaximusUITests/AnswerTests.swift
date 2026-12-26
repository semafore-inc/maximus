import AppKit
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusUI

/// Answers in the bar's field, and what the bar says to somebody who speaks while the screen is paused.
@MainActor struct AnswerTests {
    /// Shows cards when a test says so, and writes down what it is told.
    private final class Asking: Core {
        var next = "[]"
        var events: [JSONValue] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            if let event = try? JSONValue(parsing: eventJSON) { events.append(event) }
            defer { next = "[]" }
            return next
        }
    }
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var samples = 0
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) {}
        func send(_ frame: CapturedFrame) {}
        func drop(_ why: Dropping) {}
        func send(samples: [Float]) { self.samples += samples.count }
    }

    private let clock = ManualClock(), core = Asking(), link = Link(), microphone = FakeMicrophone()
    private let model: AppModel

    init() {
        var settings = AppSettings()
        (settings.destination, settings.finishedSetup) = (.server(address: "maximus.example.com"), true)
        model = AppModel(
            store: MemorySettings(settings), permissions: FakePermissions(.all(but: [])), clock: clock, canConnect: true, waitsForBar: false
        ) { [clock, core, link, microphone] _ in
            let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
            let session = Session(
                core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: link, clock: clock,
                destination: "test")
            return LiveComputer(session: session, tryOut: nil, start: {}, end: {})
        }
        core.next = #"[{"effect":"bar","state":"working","text":""}]"#
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(["v": 1, "epoch": 1]))
    }

    private func show(digest: String = "d") {
        core.next = #"[{"effect":"approval_show","approval":"a","digest":"\#(digest)","summary":"Click “Send” in Mail?","details":[]}]"#
        link.onEvent?(.say([:]))
    }
    private func send(_ words: String) {
        model.fieldText = words
        model.submitField()
    }
    private var answers: [Bool] { core.events.filter { $0["event"]?.string == "approval" }.compactMap { $0["yes"]?.bool } }
    private var typed: [String] { core.events.filter { $0["event"]?.string == "typed" }.compactMap { $0["text"]?.string } }

    @Test func typingYesIsTheSameAsTheButton() {
        show()
        clock.advance(by: Session.settleMs)
        send("Yes, send it")
        #expect(answers == [true] && typed.isEmpty && model.fieldText.isEmpty)
    }

    @Test func typingNoIsToo() {
        show()
        clock.advance(by: Session.settleMs)
        send("no")
        #expect(answers == [false] && typed.isEmpty && model.fieldText.isEmpty)
    }

    @Test func aNoWithMoreIsAlsoARequest() {
        show()
        clock.advance(by: Session.settleMs)
        send("no, make it five")
        #expect(answers == [false] && typed == ["no, make it five"])
    }

    /// A person types letter by letter and presses Return at once. Each letter starts the wait for a press again, and not for words.
    @Test(arguments: [("yes", true), ("no", false)]) func returnRightAfterTheLastLetterCounts(_ words: String, _ yes: Bool) {
        show()
        clock.advance(by: Session.settleMs)
        for end in words.indices {
            model.fieldText = String(words[...end])
            clock.advance(by: 60)
        }
        #expect(!model.session.canSayYes, "a press on Yes would still come too early")
        model.submitField()
        #expect(answers == [yes] && typed.isEmpty && model.fieldText.isEmpty)
    }

    @Test func whoeverChangesTheirMindIsTakenAtTheirWord() {
        show()
        clock.advance(by: Session.settleMs)
        model.fieldText = "yes"
        model.fieldText = ""
        model.submitField()
        #expect(answers.isEmpty, "Return in the empty field waits")
        send("no")
        #expect(answers == [false])
    }

    /// It was gone for a moment. The person has to be able to read it again.
    @Test func wordsForAQuestionThatHasJustComeBackStayInTheField() {
        show()
        clock.advance(by: Session.settleMs)
        core.next = #"[{"effect":"approval_hide","approval":"a"}]"#
        link.onEvent?(.say([:]))
        show()
        send("yes")
        #expect(answers.isEmpty && typed.isEmpty && model.fieldText == "yes")
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers.isEmpty)
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers == [true])
    }

    @Test func aCorrectionIsNeverAYes() {
        show()
        clock.advance(by: Session.settleMs)
        send("yes, but change the time")
        #expect(answers.isEmpty && typed == ["yes, but change the time"])
    }

    @Test(arguments: [("yes", true), ("no", false)]) func anAnswerFromBeforeTheCardStaysInTheField(_ words: String, _ yes: Bool) {
        model.fieldText = words
        show()
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers.isEmpty && typed.isEmpty && model.fieldText == words)
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers == [yes] && model.fieldText.isEmpty, "the person sees the card and presses Return again")
    }

    /// Nobody has read the new card between two presses that come so close together.
    @Test func aDoubleReturnSaysNoYesToACardThatChanged() {
        show()
        clock.advance(by: Session.settleMs)
        model.fieldText = "yes"
        show(digest: "e")
        clock.advance(by: Session.settleMs)
        for _ in 0..<3 {
            model.submitField()
            clock.advance(by: 150)
        }
        #expect(answers.isEmpty && typed.isEmpty && model.fieldText == "yes")
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers == [true])
    }

    @Test func aYesDoesNotCountForACardThatChanged() {
        show()
        clock.advance(by: Session.settleMs)
        model.fieldText = "yes"
        show(digest: "e")
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers.isEmpty && model.fieldText == "yes")
    }

    /// The X on the bar and the shortcut leave only a strip, and something else can cover the bar.
    @Test(arguments: ["minimised", "covered"]) func nothingSaysYesWhileTheCardIsHidden(_ why: String) {
        model.bar(isShown: true)
        show()
        clock.advance(by: Session.settleMs)
        #expect(model.session.canSayYes)
        if why == "minimised" { model.toggleBar() } else { model.bar(isShown: false) }
        #expect(!model.session.canSayYes)
        clock.advance(by: 5000)
        #expect(!model.session.canSayYes)
        if why == "minimised" { model.isMinimised = false } else { model.bar(isShown: true) }
        #expect(!model.session.canSayYes)
        clock.advance(by: Session.settleMs)
        #expect(model.session.canSayYes)
    }

    /// The window itself tells of it. Nothing of it is shown here.
    @Test func theBarWindowSaysThatItIsCovered() {
        var isSeen = true
        let bar = BarWindow(model: model) { _ in isSeen }
        show()
        clock.advance(by: Session.settleMs)
        #expect(model.session.canSayYes)
        isSeen = false
        NotificationCenter.default.post(name: NSWindow.didChangeOcclusionStateNotification, object: bar.panel)
        #expect(!model.session.canSayYes)
    }

    @Test func theTypedWordsStayInTheFieldUntilTheCardCouldBeReadAgain() {
        model.bar(isShown: true)
        show()
        clock.advance(by: Session.settleMs)
        model.fieldText = "yes"
        model.bar(isShown: false)
        model.bar(isShown: true)
        model.submitField()
        #expect(answers.isEmpty && model.fieldText == "yes")
        clock.advance(by: Session.settleMs)
        model.submitField()
        clock.advance(by: Session.settleMs)
        model.submitField()
        #expect(answers == [true])
    }

    @Test func stopStillStopsEverything() {
        show()
        send("stop")
        #expect(answers.isEmpty && core.events.contains { $0["event"]?.string == "stop" })
    }

    @Test func withoutAQuestionYesIsARequest() {
        send("yes")
        #expect(answers.isEmpty && typed == ["yes"])
    }

    // MARK: A paused screen

    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) { microphone.onSamples?((0..<320).map { $0.isMultiple(of: 2) ? level : -level }) }
    }

    @Test func whoeverSpeaksDuringAPauseIsToldSo() {
        model.pauseScreen(true)
        sound(0.001, ms: 1200)
        link.samples = 0
        #expect(model.session.microphone == .on && model.missing == nil)
        sound(0.2, ms: 300)
        #expect(model.missing == .paused && link.samples == 0)
        model.fixMissing()
        #expect(!model.session.isPaused && model.missing == nil && model.session.problem?.contains("say that again") == true)
    }

    @Test func itIsSaidOnceForEachPause() {
        for _ in 0..<2 {
            model.pauseScreen(true)
            sound(0.001, ms: 1200)
            sound(0.2, ms: 300)
            #expect(model.missing == .paused)
            model.clearMissing()
            sound(0.001, ms: 1200)
            sound(0.2, ms: 300)
            #expect(model.missing == nil, "the person may be talking to somebody else")
            model.pauseScreen(false)
        }
    }
}
