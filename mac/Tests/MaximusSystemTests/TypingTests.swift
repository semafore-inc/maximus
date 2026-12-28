import Carbon.HIToolbox
import CoreGraphics
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// A page takes several letters in one event for an input method: it sees no letter being pressed, and an editor that begins
/// with the first key never begins. Builds events and sends none.
struct TypingTests {
    private func strokes(_ steps: [InputStep]) -> [KeyStroke] {
        steps.compactMap { if case .stroke(let stroke) = $0 { stroke } else { nil } }
    }

    @Test func everyLetterIsAKeyPressOfItsOwn() {
        let typed = strokes(InputPlan.typing("Ab 1é", keys: .ansi))
        #expect(typed == [
            KeyStroke("A", code: 0, flags: .maskShift), KeyStroke("b", code: 11), KeyStroke(" ", code: 49), KeyStroke("1", code: 18),
            KeyStroke("é", code: 0),
        ])
        #expect(!InputPlan.typing("Ab 1é", keys: .ansi).contains { if case .text = $0 { true } else { false } })
    }

    @Test func aTabIsTheTabKey() {
        #expect(strokes(InputPlan.typing("a\tb", keys: .ansi)).map(\.code) == [0, 48, 11])
    }

    /// The modifier and its key are one press. An app that answers late in between must not get half of it.
    @Test func aShortcutIsNotCutInTheMiddle() async throws {
        let events = RecordedEvents(), runner = InputRunner(events: events)
        let steps = try InputPlan.chord(["cmd", "shift", "t"])
        let end = await withCheckedContinuation { finished in
            runner.run(steps, if: { true }, while: { _ in false }, done: { end, _ in finished.resume(returning: end) })
        }
        #expect(end == .finished && events.steps.contains(.keyDown(17, [.maskCommand, .maskShift])))
    }

    @Test func aFamilyStaysTogether() {
        #expect(strokes(InputPlan.typing("a👩‍👩‍👧é", keys: .ansi)).map(\.text) == ["a", "👩‍👩‍👧", "é"])
    }

    /// The event says the letter and its key, and Shift does not outlast it.
    @Test func aStrokeSaysItsLetterAndItsKey() throws {
        let events = OwnEvents.make(.stroke(KeyStroke("A", code: 0, flags: .maskShift)), source: nil)
        #expect(events.map(\.type) == [.keyDown, .keyUp] && events.map(\.flags) == [.maskShift, []])
        #expect(events.allSatisfy(OwnEvents.isOwn))
        for event in events {
            var (length, units) = (0, [UniChar](repeating: 0, count: 8))
            event.keyboardGetUnicodeString(maxStringLength: 8, actualStringLength: &length, unicodeString: &units)
            #expect(String(utf16CodeUnits: units, count: length) == "A")
        }
        let digit = try #require(OwnEvents.make(.stroke(KeyStroke("1", code: 18)), source: nil).first)
        #expect(digit.getIntegerValueField(.keyboardEventKeycode) == 18)
    }

    /// Single keys can press the shortcuts of a page, so not one may go anywhere else.
    @Test func theFocusIsLookedAtBeforeEveryLetter() async {
        let events = RecordedEvents(), runner = InputRunner(events: events)
        let end = await withCheckedContinuation { finished in
            runner.run(
                InputPlan.typing("Hello there", keys: .ansi), if: { true }, while: { _ in events.steps.count < 4 },
                done: { end, _ in finished.resume(returning: end) })
        }
        #expect(end == .cut(partial: true))
        #expect(events.steps.map(\.typed).joined() == "Hell")
    }

    /// An input method would take single letters for the beginning of a word of its own.
    @Test func anInputMethodGetsWholePieces() {
        #expect(InputPlan.typing("Hello", keys: nil) == [.text("Hello"), .wait(milliseconds: 6)])
    }

    @Test @MainActor func realLayoutsGiveTheirStrokes() throws {
        func layout(_ id: String) throws -> KeyLayout {
            let filter = [kTISPropertyInputSourceID as String: id] as CFDictionary
            let list = TISCreateInputSourceList(filter, true)?.takeRetainedValue() as? [TISInputSource]
            return KeyLayout(try #require(list?.first))
        }
        let french = try layout("com.apple.keylayout.French")
        #expect(french.stroke(for: "a") == KeyStroke("a", code: 12))
        #expect(french.stroke(for: "1") == KeyStroke("1", code: 18, flags: .maskShift))
        let us = try layout("com.apple.keylayout.USInternational-PC")
        #expect(us.stroke(for: "A") == KeyStroke("A", code: 0, flags: .maskShift))
        #expect(us.stroke(for: "'") == KeyStroke("'", code: 0), "that key waits for the next letter there")
    }
}
