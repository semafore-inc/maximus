import ApplicationServices
import Foundation
import MaximusKit
import os

private let log = Logger(subsystem: "inc.semafore.maximus", category: "fields")

/// Only for a measurement, never for `main`: how an app describes a field under a click, and the one that then has the
/// keyboard. One line for each, without any name of a field and without anything that is in it.
/// Used from the reader's own queue only.
final class FieldMeasure: @unchecked Sendable {
    /// What the control with the keyboard answers. Nothing if it gave no answer.
    struct Keyboard {
        var isFocused: Bool?
        var canSetValue: Bool?
        var hasEditableAncestor: Bool?
        var canSetRange: Bool?
    }

    /// How long after the look before a click the keyboard is looked at. By then the click has gone out, if it needs no yes.
    static let pause: TimeInterval = 1.5

    private var clicked: (reading: ControlReading, target: Target?)?
    private var clicks = 0

    /// The number of this click. Nothing if it is none, or if nobody may read what is there.
    func click(_ check: TargetCheck, _ reading: ControlReading) -> Int? {
        guard check.app == nil, check.point != nil else { return nil }
        clicks += 1
        clicked = check.end == nil && Self.isOpen(reading) ? (reading, check.target) : nil
        return clicked == nil ? nil : clicks
    }

    /// For a step that goes to the control with the keyboard.
    func line(_ check: TargetCheck, _ reading: ControlReading, _ keyboard: () -> Keyboard) -> String? {
        guard check.app == nil, check.point == nil, let target = check.target else { return nil }
        return line(target, reading, keyboard)
    }

    func line(afterClick number: Int, _ reading: ControlReading, _ keyboard: () -> Keyboard) -> String? {
        guard number == clicks, let clicked else { return nil }
        return line(clicked.target, reading, keyboard)
    }

    private func line(_ target: Target?, _ reading: ControlReading, _ keyboard: () -> Keyboard) -> String? {
        guard Self.isOpen(reading), !reading.at.own else { return nil }
        let (click, here, state) = (clicked?.reading.at, reading.at, keyboard())
        let isSame = clicked.map { $0.reading.identity != nil && $0.reading.identity == reading.identity }
        let names = ([here.label] + here.names).map(Self.words)
        let shown = Self.words(target?.label ?? "")
        let columns = [
            here.bundle ?? "no bundle", click.map { Self.role($0.role) } ?? "no click", Self.role(here.role),
            Self.word(state.isFocused), Self.answer(state.canSetValue), Self.word(here.secure), Self.word(isSame),
            Self.word(click.map(Self.hasName)), Self.word(Self.hasName(here)),
            Self.word(click.map { Self.hasName($0) && Self.words($0.label) == Self.words(here.label) }),
            shown.isEmpty ? "not said" : Self.word(names.contains(shown)),
            Self.answer(state.hasEditableAncestor), Self.answer(state.canSetRange),
        ]
        return columns.joined(separator: " | ")
    }

    /// Asks the control again, because a reading does not say this.
    static func keyboard(_ control: Element?) -> Keyboard {
        guard let control else { return Keyboard() }
        let ancestor = Result { try control.read("AXEditableAncestor") is Element }
        return Keyboard(
            isFocused: control.value(kAXFocusedAttribute) as? Bool, canSetValue: canSet(kAXValueAttribute, of: control),
            hasEditableAncestor: try? ancestor.get(), canSetRange: canSet(kAXSelectedTextRangeAttribute, of: control))
    }

    static func write(_ line: String, _ when: String) {
        log.notice("field, \(when, privacy: .public): \(line, privacy: .public)")
    }

    private static func canSet(_ name: String, of control: Element) -> Bool? {
        guard let node = control.node as? RealNode else { return nil }
        var isSettable = DarwinBoolean(false)
        let answer = AXUIElementIsAttributeSettable(node.ax, name as CFString, &isSettable)
        return can(answer, isSettable.boolValue, name)
    }

    static func can(_ answer: AXError, _ isSettable: Bool, _ name: String) -> Bool? {
        answer == .success ? isSettable : RealNode.saysNone(answer, for: name) ? false : nil
    }

    private static func isOpen(_ reading: ControlReading) -> Bool { reading != .hidden && reading != .nothing }
    private static func hasName(_ place: Place) -> Bool { !words(place.label).isEmpty || place.names.contains { !words($0).isEmpty } }
    private static func words(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }
    private static func role(_ role: String) -> String { role.isEmpty ? "no role" : role }
    private static func word(_ said: Bool?) -> String { said.map { $0 ? "yes" : "no" } ?? "not said" }
    private static func answer(_ said: Bool?) -> String { said.map { $0 ? "yes" : "no" } ?? "no answer" }
}
