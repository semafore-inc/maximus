import Testing

@testable import MaximusKit

struct PlaceTests {
    /// An older core does not know the field, so it is left out when there is nothing to say.
    @Test func theCoreIsToldEveryNameOfAControl() {
        let place = Place(found: true, label: "smart search field", names: ["Search or enter website name"], role: "text field")
        let told = JSONValue.fields(ControlReading(at: place, to: place).json(ReadingNames(element: "a", end: "b")))
        let names: JSONValue = ["Search or enter website name"]
        #expect(told["names"] == names && told["to"]?["names"] == names)
        #expect(JSONValue.fields(Place(found: true, label: "Bold").fields)["names"] == nil)
    }

    @Test func theCoreIsToldTheFieldAtAPlaceButNotWhatItHolds() {
        let page = Place(found: true, role: "group")
        var reading = ControlReading(at: page)
        #expect(JSONValue.fields(reading.json(ReadingNames()))["text_field"] == nil)
        reading.textField = Place(found: true, label: "Message to Priya", names: ["Write something"], role: "text area")
        let told = JSONValue.fields(reading.json(ReadingNames()))["text_field"]
        #expect(told?["label"]?.string == "Message to Priya" && told?["role"]?.string == "text area" && told?["value"] == nil)
        #expect(told?["secure"] == .bool(false))
    }
}
