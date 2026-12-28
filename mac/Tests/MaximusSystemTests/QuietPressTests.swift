import ApplicationServices
import CoreGraphics
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// A made-up control that counts how often its app was asked to press it.
private final class PressedNode: AccessibleNode, PressableNode {
    var values: [String: Any]
    var can = [kAXPressAction as String]
    var presses = 0
    var answer = QuietEnd.done
    let owner: Owner? = Owner(name: "Notes", bundle: "com.example.notes", isMaximus: false, process: 100)
    let isSecureInputOn = false
    var id: AnyHashable { ObjectIdentifier(self) }

    init(_ role: String, _ values: [String: Any] = [:]) { self.values = values.merging([kAXRoleAttribute: role]) { $1 } }
    func read(_ name: String) throws -> Any? { values[name] }
    func actions() throws -> [String] { can }
    func press() -> QuietEnd {
        presses += 1
        return answer
    }
}

/// A part of a window whose app does not answer.
private struct SilentNode: AccessibleNode {
    struct NoAnswer: Error {}
    let owner: Owner? = Owner(name: "Notes", bundle: "com.example.notes", isMaximus: false, process: 100)
    let isSecureInputOn = false
    let id: AnyHashable = "silent"
    func read(_ name: String) throws -> Any? { throw NoAnswer() }
    func actions() throws -> [String] { throw NoAnswer() }
}

/// "Keep focus on your app": a click that the control's own app can do itself, so that nothing comes to the front.
struct QuietPressTests {
    private func reading(_ node: PressedNode) -> ControlReading {
        ControlReading(at: Place(found: true, label: "Done", role: "button", secure: false), identity: Element(node).identity)
    }

    @Test func aButtonIsPressedInItsOwnApp() {
        let button = PressedNode("AXButton")
        #expect(QuietPress.press(Element(button), expecting: reading(button)) == .done)
        #expect(button.presses == 1)
    }

    @Test func aWordInsideAButtonPressesTheButton() {
        let button = PressedNode("AXButton")
        let word = PressedNode("AXStaticText", [kAXParentAttribute: Element(button)])
        #expect(QuietPress.press(Element(word), expecting: reading(button)) == .done)
        #expect(button.presses == 1 && word.presses == 0)
    }

    @Test(arguments: ["AXTextField", "AXTextArea", "AXCell", "AXRow", "AXPopUpButton", "AXMenuItem", "AXGroup"])
    func whatAClickDoesMoreToIsLeftToTheMouse(_ role: String) {
        let control = PressedNode(role)
        #expect(QuietPress.press(Element(control), expecting: reading(control)) == .notPossible)
        #expect(control.presses == 0)
    }

    @Test func aControlThatCannotBePressedIsLeftToTheMouse() {
        let button = PressedNode("AXButton")
        button.can = []
        #expect(QuietPress.press(Element(button), expecting: reading(button)) == .notPossible)
        #expect(button.presses == 0)
    }

    @Test func anotherControlThanTheOneThatWasCheckedIsNotPressed() {
        let (button, other) = (PressedNode("AXButton"), PressedNode("AXButton"))
        #expect(QuietPress.press(Element(other), expecting: reading(button)) == .notPossible)
        #expect(QuietPress.press(nil, expecting: reading(button)) == .notPossible)
        #expect(QuietPress.press(Element(button), expecting: ControlReading(at: Place(found: true, secure: false))) == .notPossible)
        #expect(button.presses == 0 && other.presses == 0)
    }

    // MARK: Web pages

    /// A control inside a page: the page, groups of the page, and the window around it.
    private func inPage(_ role: String, depth: Int = 2) -> PressedNode {
        var above = PressedNode("AXWebArea", [kAXParentAttribute: Element(PressedNode("AXScrollArea", [kAXParentAttribute: Element(PressedNode("AXWindow"))]))])
        for _ in 0..<depth { above = PressedNode("AXGroup", [kAXParentAttribute: Element(above)]) }
        return PressedNode(role, [kAXParentAttribute: Element(above)])
    }

    /// Safari answers such a press with success and the page does nothing. Only the mouse is sure there.
    @Test(arguments: ["AXLink", "AXButton", "AXCheckBox", "AXRadioButton"])
    func aControlInsideAWebPageIsLeftToTheMouse(_ role: String) {
        let control = inPage(role)
        #expect(QuietPress.press(Element(control), expecting: reading(control)) == .notPossible)
        #expect(control.presses == 0, "a press that may have worked is never followed by a click")
    }

    @Test func itIsAPageHoweverDeepTheControlSits() {
        let link = inPage("AXLink", depth: 12)
        #expect(QuietPress.press(Element(link), expecting: reading(link)) == .notPossible)
        #expect(link.presses == 0)
    }

    @Test func aWordInsideALinkOfAPageIsLeftToTheMouseToo() {
        let link = inPage("AXLink")
        let word = PressedNode("AXStaticText", [kAXParentAttribute: Element(link)])
        #expect(QuietPress.press(Element(word), expecting: reading(link)) == .notPossible)
        #expect(link.presses == 0 && word.presses == 0)
    }

    /// The toolbar of a browser is the browser's own, and so is everything in an app without pages.
    @Test func aButtonOfTheBrowserItselfIsStillPressed() {
        let toolbar = PressedNode("AXToolbar", [kAXParentAttribute: Element(PressedNode("AXWindow"))])
        let back = PressedNode("AXButton", [kAXParentAttribute: Element(toolbar)])
        #expect(QuietPress.press(Element(back), expecting: reading(back)) == .done)
        #expect(back.presses == 1)
    }

    /// Nobody knows then whether it is a page.
    @Test func ifWhatIsAroundItDoesNotAnswerItIsLeftToTheMouse() {
        let button = PressedNode("AXButton", [kAXParentAttribute: Element(SilentNode())])
        #expect(QuietPress.press(Element(button), expecting: reading(button)) == .notPossible)
        #expect(button.presses == 0)
    }

    @Test func anAppThatDoesNotAnswerMayHavePressed() {
        let button = PressedNode("AXButton")
        button.answer = .unsure
        #expect(QuietPress.press(Element(button), expecting: reading(button)) == .unsure)
    }
}

/// The same through `RealInput`, with a list in place of the computer's events.
@MainActor struct KeepFocusTests {
    private final class Presses: @unchecked Sendable {
        private let lock = NSLock()
        private var count = 0
        private var end = QuietEnd.done
        var answer: QuietEnd {
            get { lock.withLock { end } }
            set { lock.withLock { end = newValue } }
        }
        var asked: Int { lock.withLock { count } }
        func press() -> QuietEnd {
            lock.withLock {
                count += 1
                return end
            }
        }
    }

    let mac = FakeMac()
    let events = RecordedEvents()
    private let presses = Presses()
    let input: RealInput

    init() {
        var around = mac.surroundings
        around.press = { [presses] _, _ in presses.press() }
        input = RealInput(events: events, around: around) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
    }

    private func act(_ fields: [String: JSONValue]) async throws -> Outcome {
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(fields) { $1 }))
        let expected = mac.now.reading
        return await withCheckedContinuation { done in input.perform(action, expecting: expected, reply: StepReply { result, _ in done.resume(returning: result) }) }
    }
    private let click: [String: JSONValue] = ["kind": "click", "x": 500, "y": 500]

    @Test func whenFocusIsKeptAClickSendsNoEvents() async throws {
        mac.keyboard.keeps = .always
        #expect(try await act(click) == .done)
        #expect(presses.asked == 1 && events.steps.isEmpty)
        #expect(mac.now.putBack.isEmpty, "the pointer never moved")
    }

    @Test func whereTheControlDoesNotAllowItTheClickGoesAsBefore() async throws {
        mac.keyboard.keeps = .always
        presses.answer = .notPossible
        #expect(try await act(click) == .done)
        #expect(presses.asked == 1)
        #expect(events.steps.contains(.press(.left, CGPoint(x: 500, y: 500), clicks: 1)))
    }

    @Test func aPressThatMayHaveHappenedIsNotDoneASecondTime() async throws {
        mac.keyboard.keeps = .always
        presses.answer = .unsure
        #expect(try await act(click) == .cut(partial: true))
        #expect(events.steps.isEmpty)
    }

    @Test func aControlThatChangedIsNotPressed() async throws {
        mac.keyboard.keeps = .always
        let checked = mac.now.reading
        mac.change { $0.reading.identity = FakeMac.field(2) }
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(click) { $1 }))
        let outcome = await withCheckedContinuation { done in input.perform(action, expecting: checked, reply: StepReply { result, _ in done.resume(returning: result) }) }
        #expect(outcome == .failed("the control changed"))
        #expect(presses.asked == 0 && events.steps.isEmpty)
    }

    @Test func neverMeansTheMouseAsBefore() async throws {
        mac.keyboard.keeps = .never
        mac.keyboard.isHeld = true
        #expect(try await act(click) == .done)
        #expect(presses.asked == 0 && !events.steps.isEmpty)
    }

    /// Left alone, it only matters while the person writes to Maximus: a click with the mouse would take the keyboard from the bar.
    @Test func automaticKeepsItOnlyWhileThePersonWritesInTheBar() async throws {
        #expect(mac.keyboard.keeps == .automatic)
        #expect(try await act(click) == .done)
        #expect(presses.asked == 0 && !events.steps.isEmpty)
        let before = events.steps.count
        mac.keyboard.isHeld = true
        mac.keyboard.hasDraft = true
        #expect(try await act(click) == .done)
        #expect(presses.asked == 1 && events.steps.count == before)
    }

    /// The settings window, or the bar after a request was sent, has the keyboard and nobody writes. The other app has to
    /// come to the front, or nothing could be typed into it afterwards.
    @Test func automaticUsesTheMouseWhileAWindowOfMaximusHasTheKeyboardAndNothingIsWritten() async throws {
        mac.keyboard.isHeld = true
        #expect(try await act(click) == .done)
        #expect(presses.asked == 0 && events.steps.contains(.press(.left, CGPoint(x: 500, y: 500), clicks: 1)))
    }

    @Test(arguments: [["kind": "double_click", "x": 500, "y": 500], ["kind": "right_click", "x": 500, "y": 500], ["kind": "scroll", "x": 500, "y": 500, "dy": 100]] as [[String: JSONValue]])
    func onlyAPlainClickIsAPress(_ fields: [String: JSONValue]) async throws {
        mac.keyboard.keeps = .always
        #expect(try await act(fields) == .done)
        #expect(presses.asked == 0 && !events.steps.isEmpty)
    }

    @Test func nothingIsPressedAfterEverythingWasLetGo() async throws {
        mac.keyboard.keeps = .always
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(click) { $1 }))
        let expected = mac.now.reading
        let outcome = await withCheckedContinuation { done in
            input.perform(action, expecting: expected, reply: StepReply { result, _ in done.resume(returning: result) })
            input.releaseAll()
        }
        if presses.asked == 0 { #expect(outcome == .cut(partial: false)) }
        #expect(events.steps.isEmpty)
    }
}

@MainActor struct PersonActTests {
    @Test func whatThePersonDidIsToldApart() throws {
        func mouse(_ type: CGEventType, at x: Double = 50) throws -> CGEvent {
            try #require(CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: CGPoint(x: x, y: 0), mouseButton: .left))
        }
        #expect(PersonWatcher.classify(try mouse(.mouseMoved), last: .zero) == .used(.pointer))
        #expect(PersonWatcher.classify(try mouse(.leftMouseDown), last: .zero) == .used(.click))
        #expect(PersonWatcher.classify(try mouse(.rightMouseDown), last: .zero) == .used(.click))
        #expect(PersonWatcher.classify(try mouse(.leftMouseDragged), last: .zero) == .used(.click))
        let scroll = try #require(CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: 10, wheel2: 0, wheel3: 0))
        #expect(PersonWatcher.classify(scroll, last: .zero) == .used(.pointer), "someone who scrolls is reading")
        let key = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 1, keyDown: true))
        #expect(PersonWatcher.classify(key, last: nil) == .used(.typing))
    }
}
