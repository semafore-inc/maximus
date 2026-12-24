import CoreGraphics
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// Collects steps. No test in this file sends an event to the computer.
final class RecordedEvents: EventPosting, @unchecked Sendable {
    private let lock = NSLock()
    private var all: [InputStep] = []
    var steps: [InputStep] { lock.withLock { all } }
    func post(_ step: InputStep) { lock.withLock { all.append(step) } }
}

struct InputTests {
    let display = CGRect(x: 100, y: 50, width: 2000, height: 1000)

    private func action(_ fields: [String: JSONValue]) throws -> Action {
        let base: [String: JSONValue] = ["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1]
        return try Action(.object(base.merging(fields) { $1 }))
    }

    @Test func pointsCoverTheDisplayAndNeverLeaveIt() {
        #expect(DisplaySpace.point(ScreenPoint(x: 0, y: 0), on: display) == CGPoint(x: 100, y: 50))
        #expect(DisplaySpace.point(ScreenPoint(x: 500, y: 500), on: display) == CGPoint(x: 1100, y: 550))
        #expect(display.contains(DisplaySpace.point(ScreenPoint(x: 1000, y: 1000), on: display)))
        #expect(DisplaySpace.point(CGPoint(x: 1100, y: 550), in: display) == ScreenPoint(x: 500, y: 500))
    }

    @Test func aDoubleClickCountsUp() throws {
        let steps = try InputPlan.steps(for: action(["kind": "double_click", "x": 500, "y": 500]), on: display)
        let counts = steps.compactMap { if case .press(_, _, let clicks) = $0 { clicks } else { nil } }
        #expect(counts == [1, 2])
    }

    @Test func textIsNeverCutInsideACharacter() {
        let text = String(repeating: "a👩‍👩‍👧é", count: 12)
        let pieces = InputPlan.pieces(of: text)
        #expect(pieces.joined() == text)
        #expect(pieces.allSatisfy { $0.utf16.count <= 20 })
    }

    @Test func aLineBreakNeverPressesPlainReturn() {
        let steps = InputPlan.typing("Hi\nthere\r\nyou")
        let returns = steps.filter { if case .keyDown(36, _) = $0 { true } else { false } }
        #expect(returns == [.keyDown(36, .maskShift), .keyDown(36, .maskShift)])
        #expect(!steps.contains { if case .text(let text) = $0 { text.contains("\n") } else { false } })
    }

    @Test func chordsNeedOneKnownKey() throws {
        #expect(try InputPlan.chord(["cmd", "s"]).first == .keyDown(1, .maskCommand))
        #expect(throws: InputPlanError.self) { try InputPlan.chord(["cmd", "launch"]) }
        #expect(throws: InputPlanError.self) { try InputPlan.chord(["cmd"]) }
        #expect(throws: InputPlanError.self) { try InputPlan.chord(["a", "b"]) }
    }

    @Test func drawingsAreNotInput() {
        #expect(throws: InputPlanError.self) { try InputPlan.steps(for: action(["kind": "note", "text": "x"]), on: display) }
    }

    @Test func everyEventCarriesMaximussMark() throws {
        let steps: [InputStep] = [
            .press(.left, .zero, clicks: 1), .release(.right, .zero, clicks: 1), .drag(.zero), .scroll(at: .zero, dx: 1, dy: 2),
            .keyDown(1, .maskCommand), .keyUp(1, []), .text("hello"),
        ]
        for step in steps {
            let events = OwnEvents.make(step, source: nil)
            #expect(!events.isEmpty)
            #expect(events.allSatisfy(OwnEvents.isOwn))
        }
        #expect(OwnEvents.make(.wait(milliseconds: 1), source: nil).isEmpty)
    }

    @Test @MainActor func ownInputIsToldApartFromThePersons() throws {
        let own = try #require(OwnEvents.make(.keyDown(1, []), source: nil).first)
        #expect(PersonWatcher.classify(own, last: nil) == .nothing)
        let key = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 1, keyDown: true))
        #expect(PersonWatcher.classify(key, last: nil) == .used(.key))
        let escape = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true))
        #expect(PersonWatcher.classify(escape, last: nil) == .escape)
        let move = try #require(
            CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: 10, y: 0), mouseButton: .left))
        #expect(PersonWatcher.classify(move, last: CGPoint(x: 9, y: 0)) == .nothing)
        #expect(PersonWatcher.classify(move, last: .zero) == .used(.mouse))
    }

    @Test func nothingIsSentOnceCutReturns() async {
        for trial in 0..<200 {
            let events = RecordedEvents()
            let runner = InputRunner(events: events)
            let steps = (0..<400).map { InputStep.text("\($0)") }
            await withCheckedContinuation { finished in
                runner.run(steps, if: { true }, done: { _ in finished.resume() })
                usleep(UInt32(trial))
                runner.cut()
                let atCut = events.steps.count
                usleep(200)
                #expect(events.steps.count == atCut)
            }
        }
    }

    @Test func cutLetsGoOfWhatIsHeld() async throws {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let end = await withCheckedContinuation { finished in
            runner.run(
                [.press(.left, .zero, clicks: 1), .keyDown(1, .maskCommand), .wait(milliseconds: 150), .keyUp(1, [])],
                if: { true }, done: { finished.resume(returning: $0) })
            usleep(50_000)
            runner.cut()
        }
        #expect(end == .cut(partial: true))
        #expect(events.steps.contains(.release(.left, .zero, clicks: 1)))
        #expect(events.steps.contains(.keyUp(1, [])))
        let count = events.steps.count
        runner.cut()
        #expect(events.steps.count == count, "letting go twice sends nothing more")
    }

    @Test func aChangedControlGetsNoInput() async {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let end = await withCheckedContinuation { finished in
            runner.run([.press(.left, .zero, clicks: 1)], if: { false }, done: { finished.resume(returning: $0) })
        }
        #expect(end == .changed && events.steps.isEmpty)
    }

    @Test func appNamesAreNeverPaths() {
        #expect(InstalledApps.find("../../bin/sh") == nil)
        #expect(InstalledApps.find("") == nil)
        #expect(InstalledApps.find("No Such App 4711") == nil)
    }

    @Test func picturesWithAHiddenAppAreDropped() {
        let privacy = Privacy(leftOut: [1, 20])
        let hidden: Set<String> = ["com.example.bank"]
        #expect(privacy.allows(running: [(20, "com.example.bank"), (30, "com.example.sheet")], hidden: hidden, own: 1))
        #expect(!privacy.allows(running: [(21, "com.example.bank")], hidden: hidden, own: 1), "it opened after the last look")
        #expect(!Privacy(leftOut: []).allows(running: [], hidden: [], own: 1), "Maximus's own windows must be left out")
    }

    @Test func rolesAreTheWordsTheCoreKnows() {
        #expect(Roles.words(role: "AXButton", subrole: "") == "button")
        #expect(Roles.words(role: "AXMenuBarItem", subrole: "") == "menu bar item")
        #expect(Roles.words(role: "AXPopUpButton", subrole: "") == "pop up button")
        #expect(Roles.words(role: "AXCheckBox", subrole: "") == "check box")
        #expect(Roles.words(role: "AXTextField", subrole: "AXSecureTextField") == "secure text field")
        #expect(Roles.words(role: "AXWebArea", subrole: "") == "web area")
    }
}

struct WindowReaderTests {
    @Test func attachmentsAreFoundByTheirNames() {
        for name in ["chart.pdf", "Spring bookings.xlsx", "notes.v2.txt", "photo.jpeg"] { #expect(WindowReader.isFileName(name)) }
        for text in ["Send", "Version 2.0", "Done.", "folder/", "a/b.pdf", ".hidden", ""] { #expect(!WindowReader.isFileName(text)) }
    }

    @Test func aCutTextIsAlwaysTooLongToApprove() {
        #expect(WindowReader.shortened("Hello") == "Hello")
        #expect(WindowReader.shortened(String(repeating: "a", count: 300_000)).count > 200_000)
    }
}
