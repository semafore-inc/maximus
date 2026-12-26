import ApplicationServices
import Foundation
import MaximusKit
import os

private let log = Logger(subsystem: "inc.semafore.maximus", category: "fields")

/// Only for a measurement, never for `main`: how an app describes a field under a click, and the one that then has the
/// keyboard. One line for each, without any name of a field and without anything that is in it.
/// Used from the reader's own queue only.
final class FieldMeasure: @unchecked Sendable {
    struct Keyboard {
        var isFocused: Bool?
        var isEditable: Bool?
    }

    private var clicked: ControlReading?

    /// Nothing for a click, and for a control that nobody may read.
    func line(_ check: TargetCheck, _ reading: ControlReading, _ keyboard: () -> Keyboard) -> String? {
        guard check.app == nil, reading != .hidden, reading != .nothing else { return nil }
        guard check.point == nil else {
            clicked = check.end == nil ? reading : nil
            return nil
        }
        guard let target = check.target, !reading.at.own else { return nil }
        let (click, here, state) = (clicked?.at, reading.at, keyboard())
        let isSame = clicked.map { $0.identity != nil && $0.identity == reading.identity }
        let names = ([here.label] + here.names).map(Self.words)
        let shown = Self.words(target.label)
        let columns = [
            here.bundle ?? "no bundle", click.map { Self.role($0.role) } ?? "no click", Self.role(here.role),
            Self.word(state.isFocused), Self.word(state.isEditable), Self.word(here.secure), Self.word(isSame),
            Self.word(click.map(Self.hasName)), Self.word(Self.hasName(here)),
            Self.word(click.map { Self.hasName($0) && Self.words($0.label) == Self.words(here.label) }),
            shown.isEmpty ? "not said" : Self.word(names.contains(shown)),
        ]
        return columns.joined(separator: " | ")
    }

    /// Asks the control again, because a reading does not say this.
    static func keyboard(_ control: Element?) -> Keyboard {
        guard let control else { return Keyboard() }
        return Keyboard(isFocused: control.value(kAXFocusedAttribute) as? Bool, isEditable: canBeWritten(control))
    }

    static func write(_ line: String) { log.notice("field: \(line, privacy: .public)") }

    private static func canBeWritten(_ control: Element) -> Bool? {
        guard let node = control.node as? RealNode else { return nil }
        var can = DarwinBoolean(false)
        return AXUIElementIsAttributeSettable(node.ax, kAXValueAttribute as CFString, &can) == .success ? can.boolValue : nil
    }

    private static func hasName(_ place: Place) -> Bool { !words(place.label).isEmpty || place.names.contains { !words($0).isEmpty } }
    private static func words(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }
    private static func role(_ role: String) -> String { role.isEmpty ? "no role" : role }
    private static func word(_ answer: Bool?) -> String { answer.map { $0 ? "yes" : "no" } ?? "not said" }
}
