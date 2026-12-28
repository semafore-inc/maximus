import AppKit
import Carbon.HIToolbox
import CoreGraphics
import Foundation
import MaximusKit
import os

extension OwnEvents {
    /// Builds the events for a step, or none for a wait. Building one does not send it.
    static func make(_ step: InputStep, source: CGEventSource?) -> [CGEvent] {
        let events =
            switch step {
            case .text(let text): [true, false].map { typed(KeyStroke(text, code: 0), down: $0, source) }
            case .stroke(let stroke): [true, false].map { typed(stroke, down: $0, source) }
            default: [single(step, source)]
            }
        return events.compactMap { event in
            event?.setIntegerValueField(.eventSourceUserData, value: tag)
            return event
        }
    }

    private static func single(_ step: InputStep, _ source: CGEventSource?) -> CGEvent? {
        let event: CGEvent?
        switch step {
        case .move(let point): event = mouse(.mouseMoved, .left, point, 0, source)
        case .press(let button, let point, let clicks):
            event = mouse(button == .left ? .leftMouseDown : .rightMouseDown, button, point, clicks, source)
        case .release(let button, let point, let clicks):
            event = mouse(button == .left ? .leftMouseUp : .rightMouseUp, button, point, clicks, source)
        case .drag(let point): event = mouse(.leftMouseDragged, .left, point, 1, source)
        case .rightDrag(let point): event = mouse(.rightMouseDragged, .right, point, 1, source)
        case .scroll(let point, let dx, let dy):
            event = CGEvent(
                scrollWheelEvent2Source: source, units: .pixel, wheelCount: 2, wheel1: wheel(-dy), wheel2: wheel(-dx),
                wheel3: 0)
            event?.location = point
            event?.flags = []
        case .keyDown(let key, let flags): event = self.key(key, flags, down: true, source)
        case .keyUp(let key, let flags): event = self.key(key, flags, down: false, source)
        case .text, .stroke, .wait: event = nil
        }
        return event
    }

    /// The core allows at most one screen. This only makes sure that no number can end the app.
    private static func wheel(_ distance: Double) -> Int32 {
        distance.isFinite ? Int32(min(max(distance, -100_000), 100_000)) : 0
    }

    /// The letter goes with the key, so that another layout on the way makes no other letter of it.
    private static func typed(_ stroke: KeyStroke, down: Bool, _ source: CGEventSource?) -> CGEvent? {
        let units = Array(stroke.text.utf16)
        let event = CGEvent(keyboardEventSource: source, virtualKey: stroke.code, keyDown: down)
        event?.flags = down ? stroke.flags : []
        event?.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
        return event
    }

    private static func mouse(
        _ type: CGEventType, _ button: MouseButton, _ point: CGPoint, _ clicks: Int, _ source: CGEventSource?
    ) -> CGEvent? {
        let event = CGEvent(
            mouseEventSource: source, mouseType: type, mouseCursorPosition: point,
            mouseButton: button == .left ? .left : .right)
        // Left out, macOS takes the modifiers that the source has by then. After Command and T, that made clicks open new tabs.
        event?.flags = []
        event?.setIntegerValueField(.mouseEventClickState, value: Int64(clicks))
        return event
    }

    private static func key(_ code: CGKeyCode, _ flags: CGEventFlags, down: Bool, _ source: CGEventSource?) -> CGEvent? {
        let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
        event?.flags = flags
        return event
    }
}

/// The only code in Maximus that sends input to the computer. It cannot be made without the live mode's permit.
public final class RealEvents: EventPosting, @unchecked Sendable {
    private let source = CGEventSource(stateID: .privateState)

    public init(permit: RealInputPermit) {}

    public func post(_ step: InputStep) {
        for event in OwnEvents.make(step, source: source) {
            OwnEvents.noteSent()
            event.post(tap: .cghidEventTap)
        }
    }
}

private let log = Logger(subsystem: "inc.semafore.maximus", category: "input")

/// What `RealInput` asks of macOS besides sending events. Tests answer for themselves.
struct Surroundings: Sendable {
    /// Someone may be typing a password, which also hides their keys from Maximus.
    let isSecureInputOn: @Sendable () -> Bool
    let read: @Sendable (_ start: CGPoint?, _ end: CGPoint?) -> ControlReading
    /// What has the keyboard. An error if that could not be found out, or if it is in a hidden app.
    let focus: @Sendable () throws -> ControlIdentity?
    /// Whether a hidden app's window lies over what belongs to these processes.
    let isCovered: @Sendable (CGPoint, [pid_t]) -> Bool
    let keyboard: OwnKeyboard
    let pointer: @Sendable () -> CGPoint?
    let putPointerBack: @Sendable (CGPoint) -> Void
    let findApp: @Sendable (String?, ControlReading?) -> URL?
    let openApp: @Sendable (URL, @escaping @Sendable ((any Error)?) -> Void) -> Void
    /// Asks the app of the control at this point to press it, if it is the one that was checked. See `QuietPress`.
    var press: @Sendable (CGPoint, ControlReading) -> QuietEnd = { _, _ in .notPossible }

    static func real(permit: RealInputPermit, reader: AccessibilityReader, hidden: HiddenApps, keyboard: OwnKeyboard) -> Surroundings {
        Surroundings(
            isSecureInputOn: { IsSecureEventInputEnabled() },
            read: { reader.readNow($0, end: $1, window: .never) },
            focus: { try reader.focusIdentity() },
            isCovered: { hidden.areInTheWay(at: $0, of: $1) }, keyboard: keyboard,
            pointer: { CGEvent(source: nil)?.location }, putPointerBack: { CGWarpMouseCursorPosition($0) },
            findApp: { bundle, reading in
                bundle.map(hidden.now.contains) == true ? nil : InstalledApps.checked(bundle, expecting: reading)
            },
            openApp: { url, done in
                NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { @Sendable _, error in
                    done(error)
                }
            },
            press: { QuietPress.press(Element.at($0), expecting: $1) })
    }

    /// The last look before the first step.
    func isRight(_ expecting: ControlReading, _ start: CGPoint?, _ end: CGPoint?, types: Bool) -> Bool {
        guard !isSecureInputOn(), !(types && keyboard.isHeld), let identity = expecting.identity else { return false }
        let now = read(start, end)
        guard now.at != .hidden, now.to != .hidden, !now.at.own, now.to?.own != true, now.isSameControl(as: expecting) else { return false }
        // The app that keys go to can change while the control is read.
        return !types || isStill(identity)
    }

    /// The look before each later step that types, presses, scrolls or drops.
    func mayGoOn(_ step: InputStep, _ expecting: ControlReading) -> Bool {
        guard !isSecureInputOn() else { return false }
        switch step {
        case .press(_, let point, _), .scroll(let point, _, _): return !isCovered(point, expecting.identity?.processes ?? [])
        case .release(_, let point, _): return !isCovered(point, expecting.endIdentity?.processes ?? [])
        default:
            guard let why = whyKeysStop(expecting.identity), !isSameFieldBuiltAnew(expecting) else { return true }
            // Half a text on the screen looks like a fault. This says whose it was, and nothing of what was typed or where.
            log.notice("typing stopped half way: \(why, privacy: .public)")
            return false
        }
    }

    /// Many web pages build their field anew with every letter, and an app that is busy may not answer at once. Half a text
    /// helps nobody then. The rest may go to a field of the same name in the same app, but never to one that hides what is typed.
    private func isSameFieldBuiltAnew(_ expecting: ControlReading) -> Bool {
        guard let identity = expecting.identity, expecting.at.found else { return false }
        for _ in 0..<Self.looksForField {
            guard !keyboard.isHeld, !isSecureInputOn() else { return false }
            let now = read(nil, nil), (at, was) = (now.at, expecting.at)
            if at.found, let found = now.identity, isStill(found) {
                // A name that is only shown in an empty field goes away with the first letter.
                let isNamed = at.label == was.label || at.label.isEmpty
                return isNamed && !at.own && at.secure == false && at.role == was.role && at.bundle == was.bundle
                    && found.processes == identity.processes
            }
            usleep(20_000)
        }
        return false
    }
    private static let looksForField = 5

    /// Nothing when the keys still go to the control that was checked.
    func whyKeysStop(_ expected: ControlIdentity?) -> String? {
        guard !keyboard.isHeld else { return "Maximus itself has the keyboard" }
        guard let expected else { return "no control was checked" }
        guard let now = try? focus() else { return "the app did not say what has the keyboard" }
        guard now != expected else { return nil }
        return now.processes == expected.processes ? "another control of the same app has the keyboard" : "another app has the keyboard"
    }

    /// The control once it holds the text, or after a moment if it never does. The app may still be taking the last keys.
    func whenTyped(_ text: String, since before: ControlReading?, last: ControlReading) -> ControlReading {
        guard !text.isBlank, let held = before?.heldText else { return last }
        let count = held.count(of: text)
        var now = last
        for _ in 0..<Self.looksForText {
            guard now.identity == before?.identity, let holds = now.heldText, holds.count(of: text) <= count, !isSecureInputOn() else { break }
            usleep(30_000)
            now = read(nil, nil)
        }
        return now
    }
    private static let looksForText = 12

    private func isStill(_ identity: ControlIdentity) -> Bool { (try? focus()) == identity }
}

/// Carries out the core's `perform`, after one more look at the control.
@MainActor public final class RealInput: InputPerforming {
    private let runner: InputRunner
    private let around: Surroundings
    private var round = 0
    private let displays: @MainActor (Int) -> CGRect?

    public convenience init(
        permit: RealInputPermit, reader: AccessibilityReader, hidden: HiddenApps, keyboard: OwnKeyboard,
        displays: @escaping @MainActor (Int) -> CGRect?
    ) {
        self.init(
            events: RealEvents(permit: permit),
            around: .real(permit: permit, reader: reader, hidden: hidden, keyboard: keyboard), displays: displays)
    }

    init(events: any EventPosting, around: Surroundings, displays: @escaping @MainActor (Int) -> CGRect?) {
        runner = InputRunner(events: events)
        self.around = around
        self.displays = displays
    }

    public func releaseAll() {
        round += 1
        runner.cut()
    }

    public func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) {
        if action.kind == .openApp { return open(action.json["bundle"]?.string, expecting, reply: reply) }
        guard let display = displays(action.display) else { return reply(.failed("that display is gone")) }
        // Keys may be pressed with no focused control. Everything else needs one that was checked.
        guard let expecting, action.kind == .key || expecting.at.found else { return reply(.failed("not checked")) }
        let types = action.kind == .type || action.kind == .key
        guard !types || around.keyboard.giveUp() else { return reply(.failed("Maximus itself has the keyboard")) }
        let steps: [InputStep], keys = KeyLayout.current()
        do {
            let byKey = !keys.composes && Roles.takesLetters(expecting.at.role)
            steps = try InputPlan.steps(for: action, on: display, keys: keys, byKey: byKey)
        } catch {
            return reply(.failed("this step is not possible: \(error)"))
        }
        let start = action.point.map { DisplaySpace.point($0, on: display) }
        let end = action.kind == .drag ? action.end.map { DisplaySpace.point($0, on: display) } : nil
        let asBefore: @MainActor () -> Void = { [self] in send(steps, expecting, start: start, end: end, on: display, types: types, text: action.kind == .type ? action.text : nil, reply: reply) }
        if action.kind == .click, let start, around.keyboard.keepsFocus {
            pressQuietly(at: start, expecting, reply: reply, orElse: asBefore)
        } else {
            asBefore()
        }
    }

    /// Where the control's own app can do the click, no event is sent. Otherwise it goes as it always did.
    private func pressQuietly(at start: CGPoint, _ expecting: ControlReading, reply: StepReply, orElse send: @escaping @MainActor () -> Void) {
        let (started, end) = (round, QuietEndBox())
        let observation = InputObservation()
        runner.run(
            [], if: { [around] in
                guard around.isRight(expecting, start, nil, types: false) else { return false }
                observation.before = around.read(start, nil)
                return true
            },
            // Like a step, it never happens once everything was let go.
            last: { [around] in
                end.set(around.press(start, expecting))
                if !around.isSecureInputOn() { observation.after = around.read(start, nil) }
            },
            done: { [weak self] result, at in
                let pressed = end.value
                Task { @MainActor in
                    if result == .changed { return reply(.failed("the control changed"), at: at) }
                    switch pressed {
                    case .done:
                        reply(.done, at: at, facts: observation.after.flatMap {
                            InputObservation.facts(before: observation.before, after: $0, text: nil)
                        })
                    case .unsure: reply(.cut(partial: true), at: at)
                    // Nothing was pressed: it was let go first, or the control does not allow it.
                    case .notPossible, nil: if pressed != nil, self?.round == started { send() } else { reply(.cut(partial: false), at: at) }
                    }
                }
            })
    }

    private func send(
        _ steps: [InputStep], _ expecting: ControlReading, start: CGPoint?, end: CGPoint?, on display: CGRect, types: Bool, text: String?, reply: StepReply
    ) {
        let pointer = types ? nil : around.pointer()
        let observation = InputObservation()
        runner.run(
            steps,
            if: { [around] in
                guard around.isRight(expecting, start, end, types: types) else { return false }
                if types {
                    let before = around.read(nil, nil)
                    guard before.isSameControl(as: expecting), !around.isSecureInputOn(),
                        around.whyKeysStop(expecting.identity) == nil else { return false }
                    observation.before = before
                } else {
                    observation.before = around.read(start, end)
                }
                return true
            },
            while: { [around] in around.mayGoOn($0, expecting) },
            retreat: InputRunner.Retreat(
                away: { [around] in InputPlan.away(from: $0, on: display) { around.isCovered($0, []) } },
                startIsClickable: Roles.isClickable(expecting.at.role),
                mayEscape: { [around] in !around.isSecureInputOn() }),
            // The click moved the person's pointer, so it is put back where they left it.
            last: { [around] in if let pointer { around.putPointerBack(pointer) } },
            // The time from there, and not when the main thread gets to it: pictures from in between show what the step did.
            done: { [around] result, at in
                // What was typed may have gone to Maximus instead.
                let isLost = types && around.keyboard.isHeld
                var facts: JSONValue?
                if result == .finished, !isLost, !around.isSecureInputOn() {
                    var after = around.read(start, end)
                    if let text { after = around.whenTyped(text, since: observation.before, last: after) }
                    // Native apps often apply a click or scroll after the input event has returned.
                    if observation.before?.state != nil || observation.before?.scroll != nil {
                        for _ in 0..<4 {
                            if after.state != observation.before?.state || after.scroll != observation.before?.scroll { break }
                            guard !around.isSecureInputOn() else { break }
                            usleep(30_000)
                            after = around.read(start, end)
                        }
                    }
                    facts = InputObservation.facts(before: observation.before, after: after, text: text)
                }
                Task { @MainActor in
                    switch result {
                    case .finished where isLost: reply(.cut(partial: true), at: at)
                    case .finished: reply(.done, at: at, facts: facts)
                    case .changed: reply(.failed("the control changed"), at: at)
                    case .cut(let partial): reply(.cut(partial: partial), at: at)
                    }
                }
            })
    }

    /// Opens exactly the app the core judged, never a document or whatever has the name by now.
    private func open(_ bundle: String?, _ expecting: ControlReading?, reply: StepReply) {
        guard let url = around.findApp(bundle, expecting) else { return reply(.failed("not the app that was checked")) }
        let started = round
        around.openApp(url) { [weak self] error in
            let outcome: Outcome = error.map { .failed($0.localizedDescription) } ?? .done
            // macOS cannot take an opening app back, but after Stop it does not count as done.
            Task { @MainActor in reply(self?.round == started ? outcome : .cut(partial: true)) }
        }
    }
}

/// Carries how a quiet press went from the input queue to the main thread.
private final class QuietEndBox: @unchecked Sendable {
    private let lock = NSLock()
    private var end: QuietEnd?
    /// Nothing if it was never asked for.
    var value: QuietEnd? { lock.withLock { end } }
    func set(_ end: QuietEnd) { lock.withLock { self.end = end } }
}

extension ControlReading {
    /// The approval's words are the core's to compare. Here it has to be the very same control, not one like it.
    func isSameControl(as other: ControlReading) -> Bool {
        at == other.at && to == other.to && window == other.window && value == other.value
            && browserUI == other.browserUI && identity == other.identity && endIdentity == other.endIdentity
    }
}

extension ControlReading {
    /// What the field holds, also if that is nothing. Nothing here if it did not say, or if only its beginning was read.
    var heldText: String? {
        guard let value else { return isEmptyField ? "" : nil }
        return value.unicodeScalars.count < CardText.longestValue ? value : nil
    }
}

extension String {
    var isBlank: Bool { allSatisfy(\.isWhitespace) }

    /// How often it holds this text, in whatever writing the app gave it.
    func count(of text: String) -> Int { plainWriting.components(separatedBy: text.plainWriting).count - 1 }

    /// Pages and apps write other spaces, quotes, dashes and capitals than were typed.
    private var plainWriting: String {
        let signs = [
            ("\u{A0}", " "), ("“", "\""), ("”", "\""), ("‘", "'"), ("’", "'"), ("…", "..."), ("--", "-"), ("—", "-"), ("–", "-"), ("\r\n", "\n"),
        ]
        return signs.reduce(lowercased()) { $0.replacingOccurrences(of: $1.0, with: $1.1) }
    }
}

/// Read on the input queue before and after a step. Only counts and flags leave the device.
final class InputObservation: @unchecked Sendable {
    var before: ControlReading?
    var after: ControlReading?

    static func facts(before: ControlReading?, after: ControlReading, text: String?) -> JSONValue? {
        guard let before, before.at.found, after.at.found, before.at.secure == false, after.at.secure == false,
            !before.at.own, !after.at.own else { return nil }
        var fields: [String: JSONValue] = [:]
        if let identity = before.identity, identity == after.identity {
            // White space counts as nothing, so after a space nobody can tell whether an empty field stayed empty.
            let hasLetters = text.map { !$0.isBlank } ?? false
            if let old = hasLetters ? before.heldText : before.value, let new = hasLetters ? after.heldText : after.value {
                fields["changed"] = .bool(old != new)
                if let text, !text.isEmpty { fields["text"] = .array([old, new].map { .number(Double($0.count(of: text))) }) }
            }
            if let old = before.state, let new = after.state {
                fields["state"] = .array([.string(old), .string(new)])
            }
        }
        if let old = before.scroll, let new = after.scroll, old.identity == new.identity {
            let vertical = old.vertical.flatMap { a in new.vertical.map { abs(a - $0) > 0.000001 } }
            let horizontal = old.horizontal.flatMap { a in new.horizontal.map { abs(a - $0) > 0.000001 } }
            if vertical != nil || horizontal != nil {
                fields["scrolled"] = .bool(vertical == true || horizontal == true)
            }
        }
        return fields.isEmpty ? nil : .object(fields)
    }
}
