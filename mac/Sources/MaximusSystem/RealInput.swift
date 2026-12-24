import AppKit
import Carbon.HIToolbox
import CoreGraphics
import Foundation
import MaximusKit

extension OwnEvents {
    /// Builds the events for a step, or none for a wait. Building one does not send it.
    static func make(_ step: InputStep, source: CGEventSource?) -> [CGEvent] {
        let events =
            if case .text(let text) = step {
                [true, false].map { typed(text, down: $0, source) }
            } else {
                [single(step, source)]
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
        case .scroll(let point, let dx, let dy):
            event = CGEvent(
                scrollWheelEvent2Source: source, units: .pixel, wheelCount: 2, wheel1: Int32(clamping: Int(-dy)),
                wheel2: Int32(clamping: Int(-dx)), wheel3: 0)
            event?.location = point
        case .keyDown(let key, let flags): event = self.key(key, flags, down: true, source)
        case .keyUp(let key, let flags): event = self.key(key, flags, down: false, source)
        case .text, .wait: event = nil
        }
        return event
    }

    private static func typed(_ text: String, down: Bool, _ source: CGEventSource?) -> CGEvent? {
        let units = Array(text.utf16)
        let event = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down)
        event?.flags = []
        event?.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
        return event
    }

    private static func mouse(
        _ type: CGEventType, _ button: MouseButton, _ point: CGPoint, _ clicks: Int, _ source: CGEventSource?
    ) -> CGEvent? {
        let event = CGEvent(
            mouseEventSource: source, mouseType: type, mouseCursorPosition: point,
            mouseButton: button == .left ? .left : .right)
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
        for event in OwnEvents.make(step, source: source) { event.post(tap: .cghidEventTap) }
    }
}

/// What `RealInput` asks of macOS besides sending events. Tests answer for themselves.
struct Surroundings: Sendable {
    /// Someone may be typing a password, which also hides their keys from Maximus.
    let isSecureInputOn: @Sendable () -> Bool
    let read: @Sendable (_ start: CGPoint?, _ end: CGPoint?) -> ControlReading
    /// Remembers what has the keyboard, and gives a check that it still does. Nothing if that could not be found out.
    let holdFocus: @Sendable () -> (@Sendable () -> Bool)?
    let pointer: @Sendable () -> CGPoint?
    let putPointerBack: @Sendable (CGPoint) -> Void
    let findApp: @Sendable (String?, ControlReading?) -> URL?
    let openApp: @Sendable (URL, @escaping @Sendable ((any Error)?) -> Void) -> Void

    static func real(permit: RealInputPermit, reader: AccessibilityReader) -> Surroundings {
        Surroundings(
            isSecureInputOn: { IsSecureEventInputEnabled() },
            read: { reader.readNow($0, end: $1, withContext: false) },
            holdFocus: {
                focusCheck(
                    { try (Element.focusedNow()?.node as? RealNode)?.ax }, isSame: { CFEqual($0, $1) })
            },
            pointer: { CGEvent(source: nil)?.location }, putPointerBack: { CGWarpMouseCursorPosition($0) },
            findApp: { InstalledApps.checked($0, expecting: $1) },
            openApp: { url, done in
                NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { @Sendable _, error in
                    done(error)
                }
            })
    }

    /// Nothing having the keyboard is an answer. Not finding out is not, and typing needs an answer every time.
    static func focusCheck<Field>(
        _ find: @escaping @Sendable () throws -> Field?, isSame: @escaping @Sendable (Field, Field) -> Bool
    ) -> (@Sendable () -> Bool)? {
        // Only used on the input queue.
        nonisolated(unsafe) let held: Field?
        do { held = try find() } catch { return nil }
        return {
            guard let now = try? find() as Field?? else { return false }
            guard let held, let now else { return held == nil && now == nil }
            return isSame(held, now)
        }
    }
}

/// Carries out the core's `perform`, after one more look at the control.
@MainActor public final class RealInput: InputPerforming {
    private let runner: InputRunner
    private let around: Surroundings
    private var round = 0
    private let displays: @MainActor (Int) -> CGRect?

    public convenience init(
        permit: RealInputPermit, reader: AccessibilityReader, displays: @escaping @MainActor (Int) -> CGRect?
    ) {
        self.init(events: RealEvents(permit: permit), around: .real(permit: permit, reader: reader), displays: displays)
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

    public func perform(_ action: Action, expecting: ControlReading?, reply: @escaping @MainActor (Outcome) -> Void) {
        if action.kind == .openApp { return open(action.json["bundle"]?.string, expecting, reply: reply) }
        guard let display = displays(action.display) else { return reply(.failed("that display is gone")) }
        // Keys may be pressed with no focused control. Everything else needs one that was checked.
        guard action.kind == .key || expecting?.at.found == true else { return reply(.failed("not checked")) }
        let steps: [InputStep]
        do {
            steps = try InputPlan.steps(for: action, on: display, keys: KeyLayout.current())
        } catch {
            return reply(.failed("this step is not possible: \(error)"))
        }
        let start = action.point.map { DisplaySpace.point($0, on: display) }
        let end = action.kind == .drag ? action.end.map { DisplaySpace.point($0, on: display) } : nil
        let types = action.kind == .type || action.kind == .key
        let pointer = types ? nil : around.pointer()
        let focus = Focus()
        runner.run(
            steps,
            if: { [around] in
                guard !around.isSecureInputOn() else { return false }
                if types {
                    guard let isTheSame = around.holdFocus() else { return false }
                    focus.isTheSame = isTheSame
                }
                let now = around.read(start, end)
                guard !now.at.own else { return false }
                return expecting.map { now.isSameControl(as: $0) } ?? true
            },
            while: { [around] in !around.isSecureInputOn() && focus.isTheSame() },
            // The click moved the person's pointer, so it is put back where they left it.
            last: { [around] in if let pointer { around.putPointerBack(pointer) } },
            done: { result in
                Task { @MainActor in
                    switch result {
                    case .finished: reply(.done)
                    case .changed: reply(.failed("the control changed"))
                    case .cut(let partial): reply(.cut(partial: partial))
                    }
                }
            })
    }

    /// Opens exactly the app the core judged, never a document or whatever has the name by now.
    private func open(_ bundle: String?, _ expecting: ControlReading?, reply: @escaping @MainActor (Outcome) -> Void) {
        guard let url = around.findApp(bundle, expecting) else { return reply(.failed("not the app that was checked")) }
        let started = round
        around.openApp(url) { [weak self] error in
            let outcome: Outcome = error.map { .failed($0.localizedDescription) } ?? .done
            // macOS cannot take an opening app back, but after Stop it does not count as done.
            Task { @MainActor in reply(self?.round == started ? outcome : .cut(partial: true)) }
        }
    }
}

extension ControlReading {
    /// The approval's words are the core's to compare. Here only the control itself has to be the same.
    func isSameControl(as other: ControlReading) -> Bool {
        at == other.at && to == other.to && window == other.window && value == other.value
            && browserUI == other.browserUI
    }
}

/// Whether the field that had the keyboard when typing began still has it. Only used on the input queue.
private final class Focus: @unchecked Sendable {
    var isTheSame: @Sendable () -> Bool = { true }
}
