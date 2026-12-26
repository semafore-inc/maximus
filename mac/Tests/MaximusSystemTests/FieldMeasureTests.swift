import MaximusKit
import Testing

@testable import MaximusSystem

@Suite struct FieldMeasureTests {
    private let state = FieldMeasure.Keyboard(isFocused: true, isEditable: nil)

    private func reading(_ label: String, names: [String] = [], role: String, id: Int) -> ControlReading {
        ControlReading(
            at: Place(found: true, label: label, names: names, role: role, app: "Chat", bundle: "com.example.chat"), value: "a secret",
            identity: ControlIdentity(process: 7, element: id))
    }
    private func check(_ point: ScreenPoint?) -> TargetCheck {
        TargetCheck(id: "a", display: 1, point: point, target: Target(label: "Message", role: "text field"))
    }

    @Test func aFieldInsideTheClickedOneIsAnotherControl() {
        let measure = FieldMeasure()
        let outer = reading("", role: "group", id: 1)
        let inner = reading("Write to Alex Example", names: ["Message"], role: "text area", id: 2)
        #expect(measure.line(check(ScreenPoint(x: 1, y: 1)), outer) { state } == nil)
        let line = measure.line(check(nil), inner) { state }
        #expect(line == "com.example.chat | group | text area | yes | not said | no | no | no | yes | no | yes")
        #expect(line?.contains("Alex") == false && line?.contains("secret") == false)
    }

    @Test func theClickedFieldKeepsTheKeyboard() {
        let measure = FieldMeasure()
        let field = reading("Search", role: "search field", id: 1)
        _ = measure.line(check(ScreenPoint(x: 1, y: 1)), field) { state }
        let line = measure.line(check(nil), field) { state }
        #expect(line == "com.example.chat | search field | search field | yes | not said | no | yes | yes | yes | yes | no")
    }

    @Test func nothingIsWrittenAboutAHiddenApp() {
        #expect(FieldMeasure().line(check(nil), .hidden) { state } == nil)
        let unclicked = FieldMeasure().line(check(nil), reading("", role: "", id: 1)) { state }
        #expect(unclicked == "com.example.chat | no click | no role | yes | not said | no | not said | not said | no | not said | no")
    }
}
