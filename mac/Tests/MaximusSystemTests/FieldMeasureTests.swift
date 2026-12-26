import MaximusKit
import Testing

@testable import MaximusSystem

@Suite struct FieldMeasureTests {
    private let state = FieldMeasure.Keyboard(isFocused: true, canSetValue: false, hasEditableAncestor: true, canSetRange: nil)

    private func reading(_ label: String, names: [String] = [], role: String, id: Int) -> ControlReading {
        ControlReading(
            at: Place(found: true, label: label, names: names, role: role, app: "Chat", bundle: "com.example.chat"), value: "a secret",
            identity: ControlIdentity(process: 7, element: id))
    }
    private func check(_ point: ScreenPoint?, _ label: String = "Message") -> TargetCheck {
        TargetCheck(id: "a", display: 1, point: point, target: Target(label: label, role: "text field"))
    }
    private let point = ScreenPoint(x: 1, y: 1)

    @Test func aFieldInsideTheClickedOneIsAnotherControl() {
        let measure = FieldMeasure()
        let inner = reading("Write to Alex Example", names: ["Message"], role: "text area", id: 2)
        #expect(measure.click(check(point), reading("", role: "group", id: 1)) == 1)
        let line = measure.line(check(nil), inner) { state }
        #expect(line == "com.example.chat | group | text area | yes | no | no | no | no | yes | no | yes | yes | no answer")
        #expect(line?.contains("Alex") == false && line?.contains("secret") == false)
    }

    @Test func theClickedFieldKeepsTheKeyboard() {
        let measure = FieldMeasure()
        let field = reading("Search", role: "search field", id: 1)
        _ = measure.click(check(point), field)
        let line = measure.line(check(nil), field) { state }
        #expect(line == "com.example.chat | search field | search field | yes | no | no | yes | yes | yes | yes | no | yes | no answer")
    }

    /// So nothing has to be typed to find out what a field or a page says about itself.
    @Test func whatHasTheKeyboardAfterAClickIsTold() {
        let measure = FieldMeasure()
        let page = reading("", role: "web area", id: 1)
        #expect(measure.click(check(point, "Page"), page) == 1)
        #expect(
            measure.line(afterClick: 1, page) { state }
                == "com.example.chat | web area | web area | yes | no | no | yes | no | no | no | no | yes | no answer")
        #expect(measure.click(check(point), page) == 2)
        #expect(measure.line(afterClick: 1, page) { state } == nil, "another click came in between")
        #expect(measure.line(afterClick: 2, .hidden) { state } == nil)
    }

    @Test func nothingIsWrittenAboutAHiddenApp() {
        #expect(FieldMeasure().line(check(nil), .hidden) { state } == nil)
        #expect(FieldMeasure().click(check(point), .hidden) == nil)
        let unclicked = FieldMeasure().line(check(nil), reading("", role: "", id: 1)) { state }
        #expect(unclicked == "com.example.chat | no click | no role | yes | no | no | not said | not said | no | not said | no | yes | no answer")
    }

    @Test func aControlThatDoesNotAnswerIsNoNo() {
        let node = FakeNode("AXGroup", app: Owner(name: "Mail", bundle: "com.example.mail", isMaximus: false))
        #expect(FieldMeasure.keyboard(Element(node)).hasEditableAncestor == false)
        node.values["AXEditableAncestor"] = Element(FakeNode("AXTextArea", app: node.owner))
        #expect(FieldMeasure.keyboard(Element(node)).hasEditableAncestor == true)
        node.silent = ["AXEditableAncestor"]
        #expect(FieldMeasure.keyboard(Element(node)).hasEditableAncestor == nil)
        #expect(FieldMeasure.can(.success, true, "AXValue") == true && FieldMeasure.can(.success, false, "AXValue") == false)
        #expect(FieldMeasure.can(.attributeUnsupported, false, "AXValue") == false, "it answered that it has no such thing")
        #expect(FieldMeasure.can(.cannotComplete, true, "AXValue") == nil)
    }
}
