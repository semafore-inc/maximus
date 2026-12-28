import Foundation
import MaximusKit
@testable import MaximusSystem
import Testing

struct InputObservationTests {
    private func field(_ value: String) -> ControlReading {
        ControlReading(at: Place(found: true, label: "Title", role: "text field", secure: false, app: "Notes", bundle: "com.apple.Notes"),
            value: value, identity: ControlIdentity(process: 7, element: 1))
    }

    @Test func onlyCountsAndFlagsLeaveTheMac() {
        let facts = InputObservation.facts(before: field("private"), after: field("private Agenda"), text: "Agenda")
        #expect(facts == .object(["text": .array([0, 1]), "changed": true]))
        #expect(facts?.text.contains("private") == false)
        #expect(InputObservation.facts(before: field("Agenda"), after: field("Agenda"), text: "Agenda") ==
            .object(["text": .array([1, 1]), "changed": false]))
    }

    @Test func anotherFieldOrASecretProvesNothing() {
        let before = field("private")
        var after = field("Agenda")
        after.identity = ControlIdentity(process: 7, element: 2)
        #expect(InputObservation.facts(before: before, after: after, text: "Agenda") == nil)
        after = field("Agenda")
        after.at.secure = true
        #expect(InputObservation.facts(before: before, after: after, text: "Agenda") == nil)
        after.at.secure = nil
        #expect(InputObservation.facts(before: before, after: after, text: "Agenda") == nil)
        #expect(InputObservation.facts(before: nil, after: field("Agenda"), text: "Agenda") == nil)
    }
}

extension InputObservationTests {
    @Test func checkboxAndScrollAreVerifiedWithoutFieldContents() {
        let identity = ControlIdentity(process: 7, element: 1)
        var before = ControlReading(at: Place(found: true, label: "Checklist", role: "checkbox", secure: false), identity: identity)
        before.state = "off"
        var after = before
        after.state = "on"
        #expect(InputObservation.facts(before: before, after: after, text: nil) == .object(["state": ["off", "on"]]))
        before.scroll = ScrollReading(identity: identity, vertical: 0)
        after.scroll = ScrollReading(identity: identity, vertical: 0.5)
        #expect(InputObservation.facts(before: before, after: after, text: nil)?["scrolled"] == true)
        after.scroll = ScrollReading(identity: ControlIdentity(process: 7, element: 3), vertical: 0.5)
        #expect(InputObservation.facts(before: before, after: after, text: nil)?["scrolled"] == nil)
    }
}

extension InputObservationTests {
    private var empty: ControlReading {
        var reading = field("")
        (reading.value, reading.isEmptyField) = (nil, true)
        return reading
    }

    /// An empty field is an answer too. Without it, nobody learned that a text went nowhere.
    @Test func aFieldThatStaysEmptySaysThatTheTextIsNotThere() {
        #expect(InputObservation.facts(before: empty, after: empty, text: "Agenda") == .object(["text": .array([0, 0]), "changed": false]))
        #expect(InputObservation.facts(before: empty, after: field("Agenda"), text: "Agenda") == .object(["text": .array([0, 1]), "changed": true]))
        var unread = empty
        unread.isEmptyField = false
        #expect(InputObservation.facts(before: unread, after: unread, text: "Agenda") == nil, "it did not say what it holds")
    }

    /// Pages and apps put other signs in their place. That is no reason to say that the text is missing.
    @Test func aTextIsFoundInTheWritingOfTheApp() {
        for (typed, held) in [("a b", "a\u{A0}b"), ("it's \"so\"", "it’s “so”"), ("hello", "Hello"), ("wait...", "wait…"), ("a -- b", "a — b"), ("a - b", "a – b")] {
            #expect(InputObservation.facts(before: empty, after: field(held), text: typed)?["text"] == .array([0, 1]), "\(held)")
        }
    }

    /// A field with only white space counts as empty, so nobody can tell whether a space or a line break is there.
    @Test func whiteSpaceThatWasTypedIsNotCalledMissing() {
        for text in ["\n", "  "] { #expect(InputObservation.facts(before: empty, after: empty, text: text) == nil) }
        #expect(InputObservation.facts(before: empty, after: empty, text: nil) == nil, "a key such as Space")
    }

    /// Only the beginning of a very long text is read.
    @Test func whatWasNotReadToItsEndProvesNothing() {
        let long = field(String(repeating: "a", count: CardText.longestValue))
        #expect(InputObservation.facts(before: long, after: long, text: "Agenda") == nil)
    }
}
