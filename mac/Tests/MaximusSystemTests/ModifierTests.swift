import CoreGraphics
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// A Command key that stays behind turns a click on a link into a new tab. Builds events and sends none.
struct ModifierTests {
    private static let pointer: [InputStep] = [
        .move(.zero), .press(.left, .zero, clicks: 1), .release(.left, .zero, clicks: 1), .press(.right, .zero, clicks: 1),
        .release(.right, .zero, clicks: 1), .drag(.zero), .rightDrag(.zero), .scroll(at: .zero, dx: 0, dy: 5),
    ]

    /// Without flags of its own, an event takes those of its source, whatever they are by then.
    @Test(arguments: pointer) func thePointerSaysItselfThatNoModifierIsDown(_ step: InputStep) throws {
        let event = try #require(OwnEvents.make(step, source: nil).first)
        #expect(event.flags == [], "left to the source, it would hold what macOS puts there")
    }

    /// The switcher of Command and Tab stays open until an app or macOS sees Command come up.
    @Test func aModifierGoesDownAndComesUpAsAKeyOfItsOwn() throws {
        let steps = try InputPlan.chord(["cmd", "tab"]).filter { if case .wait = $0 { false } else { true } }
        #expect(steps == [.keyDown(55, .maskCommand), .keyDown(48, .maskCommand), .keyUp(48, .maskCommand), .keyUp(55, [])])
        let all = try InputPlan.chord(["shift", "cmd", "g"]).filter { if case .wait = $0 { false } else { true } }
        #expect(all == [
            .keyDown(55, .maskCommand), .keyDown(56, [.maskCommand, .maskShift]), .keyDown(5, [.maskCommand, .maskShift]),
            .keyUp(5, [.maskCommand, .maskShift]), .keyUp(56, .maskCommand), .keyUp(55, []),
        ])
        #expect(try InputPlan.chord(["cmd", "command", "tab"]).count == InputPlan.chord(["cmd", "tab"]).count, "one key, named twice")
    }

    /// macOS tells a modifier by an event of another kind, and that is what apps that follow the modifiers listen to.
    @Test func aModifierIsToldAsAChangeOfFlags() throws {
        for (step, flags) in [(InputStep.keyDown(55, .maskCommand), CGEventFlags.maskCommand), (.keyUp(55, []), [])] {
            let event = try #require(OwnEvents.make(step, source: nil).first)
            #expect(event.type == .flagsChanged && event.flags == flags)
        }
    }

    /// Two presses of fn open the list of emoji or dictation, so it is only said with the key.
    @Test func fnIsNoKeyOfItsOwn() throws {
        #expect(try InputPlan.chord(["fn", "left"]).first == .keyDown(123, .maskSecondaryFn))
    }

    @Test func aLineBreakLetsGoOfShift() {
        let keys = InputPlan.typing("a\nb", keys: .ansi).filter { if case .keyDown = $0 { true } else if case .keyUp = $0 { true } else { false } }
        #expect(keys == [.keyDown(56, .maskShift), .keyDown(36, .maskShift), .keyUp(36, .maskShift), .keyUp(56, [])])
    }

    /// Stop between the two leaves no Command behind.
    @Test func aCutChordLetsGoOfTheModifierToo() async throws {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        events.onPost = { if $0 == 2 { DispatchQueue.global().async { runner.cut() } } }
        let steps: [InputStep] = [.keyDown(55, .maskCommand), .keyDown(17, .maskCommand), .wait(milliseconds: 500), .keyUp(17, .maskCommand)]
        let end = await withCheckedContinuation { done in runner.run(steps, if: { true }, done: { end, _ in done.resume(returning: end) }) }
        #expect(end == .cut(partial: true))
        #expect(events.steps.suffix(2) == [.keyUp(17, []), .keyUp(55, [])], "the last key first, as a hand does it")
    }
}
