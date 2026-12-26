import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// Pages like those of a web chat. What is hit there is what WebKit answers for such a page, and not the field itself.
struct TextFieldAtPointTests {
    private let point = CGPoint(x: 250, y: 20)
    private let wide = CGRect(x: 100, y: 0, width: 400, height: 40)

    private func node(_ role: String, _ name: String = "", _ frame: CGRect? = nil, _ children: [FakeNode] = []) -> FakeNode {
        let frame = frame ?? wide
        let node = FakeNode(role, [kAXPositionAttribute: frame.origin, kAXSizeAttribute: frame.size])
        if !name.isEmpty { node.values[kAXDescriptionAttribute] = name }
        node.values[kAXChildrenAttribute] = children.map(Element.init)
        for child in children { child.values[kAXParentAttribute] = Element(node) }
        return node
    }
    private func field(_ children: [FakeNode] = [], role: String = "AXTextArea", name: String = "Message to Priya") -> FakeNode {
        node(role, name, nil, children)
    }
    /// Everything in a tree is only held by its parent, so the page has to live as long as the test looks.
    private func found(_ hit: FakeNode, in page: FakeNode) -> String? {
        withExtendedLifetime(page) { Element(hit).textField(at: point)?.label }
    }

    @Test func aParagraphInAFieldBelongsToIt() {
        for role in ["AXTextArea", "AXTextField"] {
            let paragraph = node("AXGroup")
            #expect(found(paragraph, in: node("AXWebArea", "", nil, [field([paragraph], role: role)])) == "Message to Priya")
        }
        let deep = node("AXGroup")
        let page = field([node("AXList", "", nil, [node("AXGroup", "Garden", nil, [deep])])])
        #expect(found(deep, in: page) == "Message to Priya", "a list, and a paragraph with a title")
    }

    /// The page has a hint over its field that it hides from Accessibility, and that still gets the click.
    @Test func whatLiesOverAFieldIsAtTheField() {
        let box = node("AXGroup", "Chat with Priya", nil, [node("AXGroup", "", nil, [field()])])
        #expect(found(box, in: node("AXWebArea", "", nil, [box])) == "Message to Priya")
        box.can = [kAXPressAction]
        #expect(found(box, in: box) == "Message to Priya", "a click in the field reaches the box around it as well")
    }

    @Test func aPlaceBesideTheFieldIsNotTheField() {
        let small = CGRect(x: 400, y: 0, width: 80, height: 40)
        let box = node("AXGroup", "", nil, [node("AXTextArea", "Message to Priya", small)])
        #expect(found(box, in: box) == nil)
        let history = node("AXGroup", "History")
        #expect(found(history, in: node("AXGroup", "", nil, [history, field()])) == nil, "it is no part of that field")
    }

    @Test func anotherControlStaysWhatItIs() {
        for role in ["AXButton", "AXLink", "AXStaticText", "AXImage", "AXCheckBox", "AXWebArea"] {
            let other = node(role, "Remove")
            #expect(found(other, in: field([other])) == nil, "\(role)")
        }
        let chip = node("AXGroup", "Priya")
        chip.can = [kAXPressAction]
        let word = node("AXGroup", "", nil, [])
        let holder = node("AXGroup", "", nil, [word])
        holder.can = [kAXPressAction]
        #expect(found(chip, in: field([chip])) == nil && found(word, in: field([holder])) == nil, "it can be pressed itself")
        let silent = node("AXGroup")
        silent.silent = ["actions"]
        #expect(found(silent, in: field([silent])) == nil, "nobody knows whether it can be pressed")
        let covered = node("AXGroup", "", nil, [field(), node("AXButton", "Voice")])
        #expect(found(covered, in: covered) == nil, "a button is there too")
        let two = node("AXGroup", "", nil, [field(), field()])
        #expect(found(two, in: two) == nil, "nobody knows which one")
        #expect(found(node("AXGroup"), in: node("AXGroup")) == nil)
        let choice = node("AXGroup")
        #expect(found(choice, in: node("AXComboBox", "Colour", nil, [choice])) == nil, "a click there can choose something")
    }

    /// The core has to know it, so that it stays closed.
    @Test func aFieldThatHidesWhatIsTypedIsToldAsSuch() throws {
        let paragraph = node("AXGroup")
        let secret = field([paragraph], role: "AXTextField", name: "Code")
        secret.values[kAXSubroleAttribute] = "AXSecureTextField"
        let place = try withExtendedLifetime(secret) { try #require(Element(paragraph).textField(at: point)).place }
        #expect(place.secure == true && place.role == "secure text field")
    }

    @Test func anEndlessPageEndsTheLook() {
        let ring = node("AXGroup")
        ring.values[kAXChildrenAttribute] = [Element(ring), Element(ring)]
        #expect(Element(ring).textField(at: point) == nil)
        ring.values[kAXParentAttribute] = Element(ring)
        #expect(Element(ring).textField(at: point) == nil)
        ring.values = [:]
    }

    /// Only for a click. Keys go where the keyboard is, and a drag is about both ends.
    @MainActor @Test func theReaderTellsItForAClickOnly() {
        let paragraph = node("AXGroup")
        let page = field([paragraph])
        withExtendedLifetime(page) {
            // Nothing changes it while the reader looks.
            nonisolated(unsafe) let hit = Element(paragraph)
            let finder = ControlFinder(
                isAllowed: { true }, at: { _ in hit }, focused: { hit }, focusedApp: { nil }, frontWindow: { _ in nil })
            let reader = AccessibilityReader(hidden: HiddenApps([], windows: { [] }) { _ in nil }, finder: finder) { _ in nil }
            let click = reader.readNow(point, end: nil)
            #expect(click.at.role == "group" && click.at.label.isEmpty && click.textField?.label == "Message to Priya")
            #expect(reader.readNow(point, end: point).textField == nil && reader.readNow(nil, end: nil).textField == nil)
        }
    }

    /// Right before the click, the app looks once more.
    @Test func anotherFieldByThenIsAnotherControl() {
        var reading = ControlReading(at: Place(found: true, role: "group"))
        reading.textField = Place(found: true, label: "Message to Priya", role: "text area")
        #expect(reading.isSameControl(as: reading))
        #expect(!reading.isSameControl(as: ControlReading(at: reading.at)))
    }
}
