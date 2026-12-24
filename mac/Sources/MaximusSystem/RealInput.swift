import AppKit
import Carbon.HIToolbox
import CoreGraphics
import Foundation
import MaximusKit
import MaximusRustCore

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

/// The only code in Maximus that sends input to the computer. It cannot be made without the Rust core's permit.
public final class RealEvents: EventPosting, @unchecked Sendable {
    private let source = CGEventSource(stateID: .privateState)

    public init(permit: RealInputPermit) {}

    public func post(_ step: InputStep) {
        for event in OwnEvents.make(step, source: source) { event.post(tap: .cghidEventTap) }
    }
}

/// Carries out the core's `perform`, after one more look at the control.
@MainActor public final class RealInput: InputPerforming {
    private let runner: InputRunner
    private let reader: AccessibilityReader
    private var round = 0
    private let displays: @MainActor (Int) -> CGRect?

    public init(permit: RealInputPermit, reader: AccessibilityReader, displays: @escaping @MainActor (Int) -> CGRect?) {
        runner = InputRunner(events: RealEvents(permit: permit))
        self.reader = reader
        self.displays = displays
    }

    public func releaseAll() {
        round += 1
        runner.cut()
    }

    public func perform(_ action: Action, expecting: ControlReading?, reply: @escaping @MainActor (Outcome) -> Void) {
        if action.kind == .openApp { return open(action.app ?? "", reply: reply) }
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
        let pointer = types ? nil : CGEvent(source: nil)?.location
        let focus = Focus()
        runner.run(
            steps,
            if: { [reader] in
                // Someone may be typing a password, which also hides their keys from Maximus.
                guard !IsSecureEventInputEnabled() else { return false }
                if types { focus.remember() }
                let now = reader.readNow(start, end: end, withContext: false)
                guard !now.at.own else { return false }
                return expecting.map { now.isSameControl(as: $0) } ?? true
            },
            while: { !IsSecureEventInputEnabled() && focus.isTheSame() },
            done: { result in
                // The click moved the person's pointer, so it is put back where they left it.
                if let pointer, result == .finished { CGWarpMouseCursorPosition(pointer) }
                Task { @MainActor in
                    switch result {
                    case .finished: reply(.done)
                    case .changed: reply(.failed("the control changed"))
                    case .cut(let partial): reply(.cut(partial: partial))
                    }
                }
            })
    }

    private func open(_ name: String, reply: @escaping @MainActor (Outcome) -> Void) {
        guard let url = InstalledApps.find(name) else { return reply(.failed("no app with that name")) }
        let started = round
        NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { @Sendable [weak self] _, error in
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
    }
}

/// The field that had the keyboard when typing began. Only used on the input queue.
private final class Focus: @unchecked Sendable {
    private var element: AXUIElement?
    func remember() { element = Element.focused()?.ax }
    func isTheSame() -> Bool {
        guard let element, let now = Element.focused()?.ax else { return element == nil }
        return CFEqual(element, now)
    }
}

/// Finds an app by its name, in the usual folders only. A name is never treated as a path.
enum InstalledApps {
    static let folders = ["/Applications", "/System/Applications", "/System/Applications/Utilities", "/Applications/Utilities"]

    static func find(_ name: String, in folders: [String] = folders) -> URL? {
        let wanted = name.trimmingCharacters(in: .whitespaces).lowercased()
        guard !wanted.isEmpty, !wanted.contains("/"), !wanted.hasPrefix(".") else { return nil }
        for folder in folders {
            let apps = (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []
            if let match = apps.first(where: { $0.lowercased() == wanted + ".app" }) {
                return URL(fileURLWithPath: folder).appendingPathComponent(match)
            }
        }
        return nil
    }
}
