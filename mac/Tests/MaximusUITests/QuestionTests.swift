import AppKit
import Foundation
import MaximusDemo
import MaximusKit
import SwiftUI
import Testing

@testable import MaximusUI

/// What happens around a question: when it begins again, and which keys answer it. The core only says what a test wants.
@MainActor struct QuestionTests {
    private final class Script: Core {
        var next: [[String: Any]] = []
        var question: [[String: Any]] = []
        var events: [String] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            events.append(eventJSON)
            // The question follows the look at the control.
            let effects = eventJSON.contains(#""event":"target_checked""#) ? question : next
            next = []
            return String(decoding: try! JSONSerialization.data(withJSONObject: effects), as: UTF8.self)
        }
        var answers: [Bool] { events.filter { $0.contains(#""event":"approval""#) }.map { $0.contains(#""yes":true"#) } }
    }

    @MainActor private struct Desk {
        let core = Script(), model: AppModel, link: Snapshots.NoLink, clock: ManualClock
        init() {
            (model, link, clock) = Snapshots.pretendServer(core: core)
            // Nobody can say yes to a card that is not there to be seen.
            model.bar(isShown: true)
        }

        func ask(_ digest: String, step: String = "s1", _ sentence: String = "Send “Hi” to Mom?", _ lines: [[String: String]] = [], about: String? = "same") {
            core.next = [["effect": "check_target", "id": step, "check": 1, "display": 1]]
            core.question = [
                ["effect": "bar", "state": "review", "text": ""],
                [
                    "effect": "approval_show", "approval": digest, "digest": digest, "summary": "Click “Send”?",
                    "card": ["sentence": sentence, "lines": lines, "about": about as Any? ?? NSNull()], "details": [["name": "Text", "value": digest]],
                ],
            ]
            link.onEvent?(.say([:]))
            clock.advance(by: 10)
        }
        func settle() { clock.advance(by: 700) }

        func mark(at point: ScreenPoint) {
            let action: [String: Any] = ["epoch": 1, "task": "t", "rev": 1, "id": "m", "frame": 1, "kind": "point", "x": point.x, "y": point.y, "text": "Here"]
            effect(["effect": "draw", "id": "m", "action": action])
        }
        func endQuestion(_ digest: String) { effect(["effect": "approval_hide", "approval": digest]) }
        private func effect(_ effect: [String: Any]) {
            core.next = [effect]
            link.onEvent?(.say([:]))
        }
    }

    /// It would jump just as the person presses. The bar grows with the card, and the look at a field can come again.
    @Test func theBarStaysWhereItIsWhileItAsks() throws {
        let desk = Desk(), bar = BarWindow(model: desk.model, isSeen: { _ in true })
        bar.fit()
        bar.settle()
        let screen = try #require(NSScreen.screens.first).frame, leave = try #require(desk.model.session.onField)
        func type(at place: NSRect) { leave(BarSpot.turned(place.insetBy(dx: 40, dy: 10), under: screen)) }
        // At the top of the screen the bar grows downwards. On a small screen it can only leave the field for the bottom, and grows upwards there.
        func hasStayed(at place: NSRect) -> Bool {
            let now = bar.panel.frame
            return now.minX == place.minX && (now.maxY == place.maxY || now.minY == place.minY)
        }
        let home = bar.panel.frame
        type(at: home)
        let away = bar.panel.frame
        #expect(!hasStayed(at: home))
        desk.ask("d1")
        #expect(desk.model.session.approval != nil)
        type(at: away)
        #expect(hasStayed(at: away), "the field is looked at again")
        bar.panel.setContentSize(NSSize(width: away.width, height: away.height + 200))
        #expect(hasStayed(at: away), "the card makes the bar larger")
        desk.core.next = [["effect": "approval_hide", "approval": "d1"]]
        desk.link.onEvent?(.say([:]))
        desk.clock.advance(by: 10)
        #expect(desk.model.session.approval == nil)
        bar.settle()
        #expect(!hasStayed(at: away), "now it may leave the field")
    }

    @Test func theCardSaysWhatTheCoreSays() throws {
        let desk = Desk()
        desk.ask("d1", "Send “Hi” to Mom?", (1...5).map { ["name": "\($0)", "value": "x"] })
        let card = try #require(desk.model.session.approval)
        #expect(card.summary == "Send “Hi” to Mom?" && card.lines.map(\.name) == ["1", "2", "3"], "never more than three")
        #expect(desk.model.session.words.headline == card.summary)
    }

    // MARK: Marks and the card

    /// The windows are made here, but never put on the screen.
    @Test func marksLieAboveMenusAndTheCardAboveThem() async throws {
        let desk = Desk(), bar = BarWindow(model: desk.model, isSeen: { _ in true })
        var shown: [OwnPanel] = []
        let overlay = ScreenOverlay(model: desk.model) { shown.append($0) }
        desk.mark(at: ScreenPoint(x: 500, y: 500))
        try await Task.sleep(for: .milliseconds(50))
        let marks = try #require(shown.map(\.level.rawValue).max())
        #expect(shown.allSatisfy { $0.level > .popUpMenu })
        #expect(shown.allSatisfy { $0.ignoresMouseEvents && !$0.canBecomeKey }, "the control beside the mark can be pressed, and the keyboard stays where it is")
        #expect(bar.panel.level < .popUpMenu, "a menu that the person opens is not covered")
        desk.ask("d1")
        try await Task.sleep(for: .milliseconds(50))
        #expect(bar.panel.level.rawValue > marks)
        desk.endQuestion("d1")
        try await Task.sleep(for: .milliseconds(50))
        #expect(bar.panel.level < .popUpMenu && !bar.panel.isVisible)
        withExtendedLifetime(overlay) {}
    }

    /// The card would jump just as the person presses.
    @Test func marksDoNotMoveTheBarDuringAQuestion() throws {
        let desk = Desk(), bar = BarWindow(model: desk.model, isSeen: { _ in true })
        bar.fit()
        bar.settle()
        let screen = try #require(NSScreen.screens.first).frame
        desk.ask("d1")
        bar.settle()
        let card = bar.panel.frame
        desk.settle()
        #expect(desk.model.session.isRead)
        desk.mark(at: Self.point(card, on: screen))
        #expect(desk.model.session.drawings.count == 1 && bar.panel.frame == card)
        #expect(desk.model.session.canSayYes && desk.model.session.isRead, "it is the same card, and still seen")
        bar.panel.setContentSize(NSSize(width: card.width, height: card.height + 40))
        #expect(bar.panel.frame.midX == card.midX, "also when the card grows")
        desk.endQuestion("d1")
        #expect(bar.panel.frame.midX != card.midX, "then it makes room")
    }

    /// Marks begin and end no step, so the bar still knows what Maximus types into. Otherwise it would jump back over the field just
    /// as the card appears.
    @Test func aMarkThatIsUpWhileMaximusTypesAndThenAsksDoesNotMoveTheBar() throws {
        let desk = Desk(), bar = BarWindow(model: desk.model, isSeen: { _ in true })
        bar.fit()
        bar.settle()
        let screen = try #require(NSScreen.screens.first).frame, leave = try #require(desk.model.session.onField)
        let home = bar.panel.frame, field = home.insetBy(dx: 40, dy: 10)
        desk.mark(at: ScreenPoint(x: 500, y: 600))
        #expect(bar.panel.frame == home, "it is not in the way")
        leave(BarSpot.turned(field, under: screen))
        let away = bar.panel.frame
        #expect(!away.intersects(field))
        desk.ask("d1")
        #expect(desk.model.session.approval != nil && bar.panel.frame == away, "the card appears")
        bar.panel.setContentSize(NSSize(width: away.width, height: away.height + 40))
        #expect(bar.panel.frame.minX == away.minX && !bar.panel.frame.intersects(field), "and grows")
        desk.settle()
        desk.mark(at: Self.point(away, on: screen))
        #expect(bar.panel.frame.minX == away.minX && desk.model.session.canSayYes, "a mark comes under the card")
        desk.endQuestion("d1")
        #expect(desk.model.session.approval == nil && !bar.panel.frame.intersects(field), "the question is over, and the typing is not")
    }

    @Test func aMarkThatScrollsWhileMaximusTypesLeavesTheFieldFree() throws {
        let desk = Desk(), bar = BarWindow(model: desk.model, isSeen: { _ in true })
        bar.fit()
        bar.settle()
        let screen = try #require(NSScreen.screens.first).frame
        let leave = try #require(desk.model.session.onField), aim = try #require(desk.model.session.onAim)
        let home = bar.panel.frame, field = home.insetBy(dx: 40, dy: 10)
        leave(BarSpot.turned(field, under: screen))
        let away = bar.panel.frame
        for y in stride(from: 900.0, through: 300, by: -100) {
            desk.mark(at: ScreenPoint(x: 500, y: y))
            #expect(bar.panel.frame == away, "a mark at \(y)")
        }
        desk.mark(at: Self.point(away, on: screen))
        #expect(!bar.panel.frame.intersects(field), "it may leave the mark, but not for the field")
        desk.model.session.clearDrawings()
        #expect(!bar.panel.frame.intersects(field), "the mark is gone, and the typing goes on")
        #expect(aim([], 1) && bar.panel.frame == home, "the work is over")
    }

    private static func point(_ frame: NSRect, on screen: NSRect) -> ScreenPoint {
        ScreenPoint(x: (frame.midX - screen.minX) / screen.width * 1000, y: (screen.maxY - frame.midY) / screen.height * 1000)
    }

    /// macOS tells an app with an event that its window is seen or hidden, so the app has to run, as the real one does. A test that
    /// takes the events itself can end the loop that all tests run in. Then the program ends without an error, and without a result.
    private static func runApp() async throws {
        let app = NSApplication.shared
        guard !app.isRunning else { return }
        app.setActivationPolicy(.accessory)
        // Not from a task: the main queue would then wait for the app to end.
        CFRunLoopPerformBlock(CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue) { MainActor.assumeIsolated { NSApplication.shared.run() } }
        CFRunLoopWakeUp(CFRunLoopGetMain())
        while !app.isRunning { try await Task.sleep(for: .milliseconds(5)) }
    }

    /// With real windows, because macOS decides what counts as seen. The layer of the marks covers the whole screen. This shows
    /// windows, so it runs only on GitHub, whose Macs nobody uses, and by itself, because the app runs until the program ends.
    @Test(.enabled(if: ProcessInfo.processInfo.environment["GITHUB_ACTIONS"] == "true" && ProcessInfo.processInfo.environment["MAXIMUS_REAL_MARKS"] == "1"))
    func aMarkOverARealCardLeavesItSeen() async throws {
        try await Self.runApp()
        let desk = Desk(), session = desk.model.session, bar = BarWindow(model: desk.model), overlay = ScreenOverlay(model: desk.model)
        let screen = try #require(NSScreen.screens.first).frame
        let cover = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        cover.isReleasedWhenClosed = false
        defer {
            for window in NSApplication.shared.windows { window.orderOut(nil) }
        }
        func wait(_ isDone: () -> Bool) async throws -> Bool {
            let end = ContinuousClock.now + .seconds(10)
            while !isDone(), ContinuousClock.now < end { try await Task.sleep(for: .milliseconds(20)) }
            return isDone()
        }
        bar.show(takingKeyboard: false)
        try #require(await wait { bar.panel.occlusionState.contains(.visible) }, "on the screen: \(bar.panel.isVisible), at \(bar.panel.frame) of \(screen)")
        desk.ask("d1")
        try await Task.sleep(for: .seconds(1))
        desk.settle()
        try #require(session.canSayYes && session.isRead)
        let card = bar.panel.frame
        for _ in 0..<5 {
            desk.mark(at: Self.point(card, on: screen))
            try await Task.sleep(for: .milliseconds(400))
            session.clearDrawings()
            try await Task.sleep(for: .milliseconds(100))
        }
        // The clock of the test stands still, so a card that was hidden for a moment would have to be read again.
        print("REAL CARD: moved: \(bar.panel.frame != card), can be answered: \(session.canSayYes && session.isRead)")
        #expect(bar.panel.frame == card && session.canSayYes && session.isRead)
        // Or this proves nothing.
        cover.level = NSWindow.Level(NSWindow.Level.question.rawValue + 1)
        cover.backgroundColor = .black
        cover.setFrame(card.insetBy(dx: -20, dy: -20), display: true)
        cover.orderFrontRegardless()
        #expect(try await wait { !session.canSayYes && !session.isRead }, "a card below another window cannot be answered")
        withExtendedLifetime(overlay) {}
    }

    /// Such as a chat that goes on. The yes is for the newest look all the same.
    @Test func aQuestionThatSaysTheSameDoesNotBeginAgain() {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        desk.ask("d2")
        #expect(session.approval?.digest == "d2" && session.canSayYes && !session.approvalChanged)
        desk.ask("d3", "Send “Hi” to Dad?")
        #expect(!session.canSayYes && session.approvalChanged)
        desk.settle()
        desk.ask("d4", "Send “Hi” to Dad?", [["name": "With it", "value": "taxes.pdf"]])
        #expect(!session.canSayYes && session.approvalChanged)
        desk.settle()
        desk.ask("d5", step: "s2", "Send “Hi” to Dad?", [["name": "With it", "value": "taxes.pdf"]])
        #expect(!session.canSayYes && !session.approvalChanged, "another step is another question")
    }

    /// Such as the end of a long message, which the sentence does not show.
    @Test(arguments: ["other", nil]) func aChangeThatTheWordsDoNotShowIsAChange(_ about: String?) {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        desk.ask("d2", about: about)
        #expect(!session.canSayYes && session.approvalChanged)
    }

    /// The core takes a question back when the window changes, and asks again after a new look. In between, a click could have
    /// been meant for what was behind it.
    @Test(arguments: [10, 500, 5000]) func aQuestionThatWasGoneWaitsAgain(_ gone: UInt64) {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        desk.core.next = [["effect": "approval_hide", "approval": "d1"]]
        desk.link.onEvent?(.say([:]))
        #expect(session.approval == nil)
        desk.clock.advance(by: gone)
        desk.ask("d2")
        #expect(!session.canSayYes && !session.approvalChanged)
        desk.settle()
        #expect(session.canSayYes)
    }

    /// The person has to see that the yes did not count.
    @Test func aQuestionThatComesAgainAfterAYesSaysSo() throws {
        let desk = Desk(), session = desk.model.session
        desk.ask("d1")
        desk.settle()
        session.answer(try #require(session.approval), yes: true)
        desk.ask("d2")
        #expect(session.approvalChanged && !session.canSayYes)
    }

    @Test func returnInTheEmptyFieldIsAYes() {
        let desk = Desk()
        desk.ask("d1")
        desk.model.submitField()
        #expect(desk.core.answers.isEmpty, "it was not there long enough to be seen")
        desk.settle()
        desk.model.fieldText = "What is this?"
        desk.model.submitField()
        #expect(desk.core.answers.isEmpty, "other words are for Maximus")
        desk.settle()
        desk.model.submitField()
        #expect(desk.core.answers == [true])
        #expect(!desk.model.session.log.joined().contains("Mom"), "a person may copy the list into a report")
    }

    /// The words on the card never promise what does not work now.
    @Test func theCardSaysHowItCanBeAnswered() {
        #expect(ApprovalCard.hint(hearsYes: true, returnIsYes: true) == "Say “yes” or press Return")
        #expect(ApprovalCard.hint(hearsYes: true, returnIsYes: false) == "Say “yes” or “no”")
        #expect(ApprovalCard.hint(hearsYes: false, returnIsYes: true) == "Return is yes, Escape is no")
        #expect(ApprovalCard.hint(hearsYes: false, returnIsYes: false) == nil)
    }

    /// Someone writes to Maximus and presses Return twice. Words that nobody gets empty the field as well.
    @Test(arguments: ["not to Mom", "clear", "  "]) func aSecondReturnIsNoYes(_ words: String) {
        let desk = Desk()
        desk.ask("d1")
        desk.settle()
        desk.model.fieldText = words
        desk.model.submitField()
        desk.clock.advance(by: Session.settleMs - 50)
        desk.model.submitField()
        #expect(desk.model.fieldText.isEmpty && desk.core.answers.isEmpty)
    }

    /// The same in the bar itself, with the keyboard in its field.
    @Test func aSecondReturnInTheBarIsNoYes() throws {
        let desk = Desk()
        desk.ask("d1")
        desk.settle()
        let bar = Bar(desk.model)
        try bar.type("not to Mom")
        #expect(desk.model.fieldText == "not to Mom")
        bar.pressReturn()
        #expect(desk.model.fieldText.isEmpty && desk.core.events.contains { $0.contains("not to Mom") }, "the first one sends it")
        bar.pressReturn()
        #expect(desk.core.answers.isEmpty)
        desk.settle()
        bar.pressReturn(isHeld: true)
        #expect(desk.core.answers.isEmpty, "a key that is still down says nothing")
        bar.pressReturn()
        #expect(desk.core.answers == [true])
    }

    /// The person writes to Maximus, and the question comes in the middle of it. They take their words back and press Return.
    @Test func aQuestionThatComesWhileSomeoneTypesGetsNoYesFromIt() throws {
        let desk = Desk()
        let bar = Bar(desk.model)
        try bar.type("not")
        desk.ask("d1")
        for _ in 0..<5 {
            desk.clock.advance(by: 150)
            try bar.type("x")
        }
        try bar.empty()
        #expect(desk.model.fieldText.isEmpty && desk.model.session.approval != nil)
        desk.clock.advance(by: Session.settleMs - 50)
        bar.pressReturn()
        #expect(desk.core.answers.isEmpty, "the card was there for a second, but the person was typing")
        desk.settle()
        bar.pressReturn()
        #expect(desk.core.answers == [true])
    }

    /// The Mac was busy, and the key was pressed before the question could be read.
    @Test func aKeyFromBeforeIsNoYes() throws {
        let desk = Desk()
        desk.ask("d1")
        let bar = Bar(desk.model)
        try bar.focus()
        desk.clock.advance(by: Session.settleMs + 100)
        bar.pressReturn(secondsAgo: 0.3)
        #expect(desk.core.answers.isEmpty)
        bar.pressReturn()
        #expect(desk.core.answers == [true])
    }

    /// Return confirms a character that is put together from several keys, as in Japanese.
    @Test func returnForACharacterThatIsNotFinishedIsNoYes() throws {
        let desk = Desk()
        desk.ask("d1")
        let bar = Bar(desk.model)
        try bar.compose("に")
        desk.settle()
        bar.pressReturn()
        #expect(desk.core.answers.isEmpty)
    }

    /// The shortcut of the Yes button takes Return before the field does.
    @Test func aHeldReturnOnTheShortcutOfYesIsNoYes() throws {
        let desk = Desk()
        desk.ask("d1")
        desk.settle()
        let bar = Bar(desk.model)
        try bar.focus()
        #expect(bar.pressShortcut(isHeld: true), "the button takes it, so nothing else does")
        #expect(desk.core.answers.isEmpty)
        #expect(bar.pressShortcut(isHeld: false) && desk.core.answers == [true])
    }

    /// The bar in a window that nobody sees, and that believes to have the keyboard.
    @MainActor private final class Bar {
        private final class Panel: NSWindow {
            override var canBecomeKey: Bool { true }
            override var isKeyWindow: Bool { true }
        }
        private let window = Panel(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)

        private let model: AppModel

        init(_ model: AppModel) {
            self.model = model
            window.isReleasedWhenClosed = false
            window.contentView = NSHostingView(rootView: BarView(model: model))
            settle()
        }

        func settle() {
            for _ in 0..<4 {
                window.contentView!.setFrameSize(window.contentView!.fittingSize)
                window.contentView!.layoutSubtreeIfNeeded()
                RunLoop.main.run(until: Date().addingTimeInterval(0.03))
            }
        }

        private static func field(in view: NSView) -> NSTextField? {
            (view as? NSTextField).flatMap { $0.isEditable ? $0 : nil } ?? view.subviews.lazy.compactMap(field).first
        }

        func focus() throws {
            let field: NSTextField = try #require(Self.field(in: window.contentView!))
            window.makeFirstResponder(field)
            settle()
        }

        func type(_ words: String) throws {
            try focus()
            try #require(window.firstResponder as? NSTextView).insertText(words, replacementRange: NSRange(location: NSNotFound, length: 0))
            settle()
        }

        /// As macOS does it: first to the buttons, and then to whatever has the keyboard.
        func empty() throws {
            let text = try #require(window.firstResponder as? NSTextView)
            text.selectAll(nil)
            text.insertText("", replacementRange: NSRange(location: NSNotFound, length: 0))
            settle()
        }

        /// Characters that are still underlined, because they are not confirmed.
        func compose(_ words: String) throws {
            try focus()
            let text = try #require(window.firstResponder as? NSTextView)
            text.setMarkedText(words, selectedRange: NSRange(location: words.utf16.count, length: 0), replacementRange: NSRange(location: NSNotFound, length: 0))
            settle()
        }

        func pressReturn(isHeld: Bool = false, secondsAgo: TimeInterval = 0) {
            if !pressShortcut(isHeld: isHeld, secondsAgo: secondsAgo) { window.firstResponder?.keyDown(with: model.currentEvent()!) }
            settle()
        }

        /// Whether a button took it.
        func pressShortcut(isHeld: Bool, secondsAgo: TimeInterval = 0) -> Bool {
            let event = NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime - secondsAgo, windowNumber: window.windowNumber, context: nil,
                characters: "\r", charactersIgnoringModifiers: "\r", isARepeat: isHeld, keyCode: 36)!
            model.currentEvent = { event }
            defer { settle() }
            return window.performKeyEquivalent(with: event)
        }
    }

    @Test func theWholeQuestionIsReadAloud() {
        let lines = [Detail("Not certain", "Whom it goes to"), Detail("Total", "$5")]
        let approval = Approval(id: "a", digest: "d", summary: "Send “Hi” in Mail?", lines: lines, details: [])
        #expect(approval.spoken == "Send “Hi” in Mail? Not certain: Whom it goes to. Total: $5")
        #expect(Approval(id: "a", digest: "d", summary: "Quit?", details: []).spoken == "Quit?")
    }

    /// A minimised bar has no view, so nothing in it changes when the question comes.
    @Test(arguments: [true, false]) func aQuestionIsReadAloud(_ isMinimised: Bool) {
        let desk = Desk()
        var heard: [String] = []
        desk.model.announce = { heard.append($0) }
        if isMinimised { desk.ask("d1", "Send “Hi” to Mom?", [["name": "With it", "value": "taxes.pdf"]]) }
        let bar = Bar(desk.model)
        if !isMinimised { desk.ask("d1", "Send “Hi” to Mom?", [["name": "With it", "value": "taxes.pdf"]]) }
        bar.settle()
        #expect(heard.filter { $0.contains("Send “Hi” to Mom? With it: taxes.pdf") }.count == 1)
        desk.settle()
        desk.ask("d2", "Send “Hi” to Mom?", [["name": "With it", "value": "taxes.pdf"]])
        bar.settle()
        #expect(heard.count { $0.contains("Mom") } == 1, "the same question, although something else changed")
    }

    @Test func escapeIsANoOnlyInTheBar() {
        let desk = Desk()
        desk.ask("d1")
        desk.model.escape()
        desk.model.fieldText = "Wait"
        desk.model.escape(isInBar: true)
        #expect(desk.core.answers.isEmpty)
        desk.model.fieldText = ""
        desk.model.escape(isInBar: true)
        #expect(desk.core.answers == [false], "at once, because a no harms nothing")
        #expect(desk.core.events.filter { $0.contains(#""event":"escape""#) }.count == 3, "twice still stops")
    }
}
