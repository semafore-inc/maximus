import CoreGraphics
import Foundation
import MaximusKit

public enum MouseButton: Sendable, Hashable { case left, right }

/// One small thing to do to the mouse or keyboard.
public enum InputStep: Sendable, Equatable {
    case move(CGPoint)
    case press(MouseButton, CGPoint, clicks: Int)
    case release(MouseButton, CGPoint, clicks: Int)
    case drag(CGPoint)
    /// Only for letting go of a right press.
    case rightDrag(CGPoint)
    case scroll(at: CGPoint, dx: Double, dy: Double)
    case keyDown(CGKeyCode, CGEventFlags)
    case keyUp(CGKeyCode, CGEventFlags)
    /// At most 20 UTF-16 units, which is what one keyboard event can carry. A page takes it for the words of an input method.
    case text(String)
    /// One letter, as its key gives it.
    case stroke(KeyStroke)
    case wait(milliseconds: Int)
}

/// A letter, and the key that gives it.
public struct KeyStroke: Sendable, Equatable {
    let text: String
    /// 0 if no single key of the layout gives this letter. The event then carries the letter all the same.
    let code: CGKeyCode
    let flags: CGEventFlags

    init(_ text: String, code: CGKeyCode, flags: CGEventFlags = []) { (self.text, self.code, self.flags) = (text, code, flags) }
}

public enum InputPlanError: Error, Equatable {
    case unknownKey(String)
    case notInput(String)
}

/// Turns an action into steps. Pure, so that it can be tested without touching the computer.
public enum InputPlan {
    static let escape: CGKeyCode = 53

    /// Where a press is let go when it must not count: on the edge of the display, straight above if possible. Menus only
    /// open when the button goes down, and a page does not take a mouse that comes up outside its window for a click.
    static func away(from point: CGPoint, on display: CGRect, isCovered: (CGPoint) -> Bool = { _ in false }) -> CGPoint {
        let side = display.minY + display.height * 0.3
        // The menu bar itself is at the top. Never the bottom, where the Dock and its Trash usually are.
        let top = point.y - display.minY > 60 ? [CGPoint(x: point.x, y: display.minY)] : []
        let places = top + [CGPoint(x: display.maxX - 1, y: side), CGPoint(x: display.minX, y: side)]
        return places.first { !isCovered($0) } ?? places[0]
    }

    /// - Parameter byKey: whether text goes out letter by letter, as from a keyboard. See `typing`.
    static func steps(for action: Action, on display: CGRect, keys: KeyLayout = .ansi, byKey: Bool = true) throws -> [InputStep] {
        func place(_ point: ScreenPoint?) throws -> CGPoint {
            guard let point else { throw InputPlanError.notInput(action.kind.rawValue) }
            return DisplaySpace.point(point, on: display)
        }
        switch action.kind {
        case .click: return press(.left, try place(action.point), times: 1)
        case .doubleClick: return press(.left, try place(action.point), times: 2)
        case .rightClick: return press(.right, try place(action.point), times: 1)
        case .drag: return drag(from: try place(action.point), to: try place(action.end))
        case .scroll:
            // Like x and y, dx and dy are thousandths of the display. Positive dy moves down the page.
            // macOS scrolls what is under the pointer, so it goes there first.
            return [
                .move(try place(action.point)), .wait(milliseconds: 20),
                .scroll(
                    at: try place(action.point), dx: action.scroll.x / 1000 * display.width,
                    dy: action.scroll.y / 1000 * display.height)
            ]
        case .type: return typing(action.text ?? "", keys: byKey ? keys : nil)
        case .key: return try chord(action.keys, on: keys)
        default: throw InputPlanError.notInput(action.kind.rawValue)
        }
    }

    private static func press(_ button: MouseButton, _ point: CGPoint, times: Int) -> [InputStep] {
        (1...times).flatMap { count -> [InputStep] in
            [.press(button, point, clicks: count), .wait(milliseconds: 20), .release(button, point, clicks: count)]
        }
    }

    private static func drag(from start: CGPoint, to end: CGPoint) -> [InputStep] {
        let moves = (1...12).flatMap { step -> [InputStep] in
            let part = Double(step) / 12
            let point = CGPoint(x: start.x + (end.x - start.x) * part, y: start.y + (end.y - start.y) * part)
            return [.drag(point), .wait(milliseconds: 12)]
        }
        return [.press(.left, start, clicks: 1), .wait(milliseconds: 40)] + moves + [.release(.left, end, clicks: 1)]
    }

    /// Every letter is a key press of its own. Chrome takes an event with more than one letter for the words of an input
    /// method, and tells the page of no key. An editor that begins with the first key, as a cell of a table does, then never begins.
    ///
    /// A line break goes as Shift and Return, because plain Return sends the message in many chat apps.
    /// - Parameter keys: without them, the text goes in pieces: for an input method, which would take single letters for the
    ///   beginning of a word, and for what is no field, where a letter could press a shortcut of the page.
    static func typing(_ text: String, keys: KeyLayout?) -> [InputStep] {
        let lines = text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        return lines.enumerated().flatMap { index, line -> [InputStep] in
            let start: [InputStep] = index == 0 ? [] : pressing(36, with: .maskShift)
            guard let keys else { return start + pieces(of: line).flatMap { [.text($0), .wait(milliseconds: 6)] } }
            return start + line.flatMap { [.stroke(keys.stroke(for: String($0))), .wait(milliseconds: 2)] }
        }
    }

    /// Never cuts a character in half.
    static func pieces(of line: String) -> [String] {
        line.reduce(into: [String]()) { pieces, character in
            if let last = pieces.last, last.utf16.count + String(character).utf16.count <= 20 {
                pieces[pieces.count - 1].append(character)
            } else {
                pieces.append(String(character))
            }
        }
    }

    static func chord(_ names: [String], on layout: KeyLayout = .ansi) throws -> [InputStep] {
        var codes: [CGKeyCode] = []
        let names = names.map { $0.lowercased() }
        let flags = CGEventFlags(names.compactMap { KeyNames.modifiers[$0] })
        for name in names where KeyNames.modifiers[name] == nil {
            if let code = KeyNames.codes[name] ?? layout.code(for: name, command: flags.contains(.maskCommand)) {
                codes.append(code)
            } else {
                throw InputPlanError.unknownKey(name)
            }
        }
        guard codes.count == 1 else { throw InputPlanError.unknownKey(names.joined(separator: "+")) }
        // Maximus must not open or minimise itself.
        guard codes[0] != 49 || !KeyNames.ownShortcuts.contains(flags) else { throw InputPlanError.notInput("own shortcut") }
        return pressing(codes[0], with: flags)
    }

    /// Each modifier goes down before the key and comes up after it, as on a real keyboard. The flags of the key alone do not
    /// tell anybody that the modifier was let go: the list of apps of Command and Tab stayed open for ever.
    private static func pressing(_ key: CGKeyCode, with flags: CGEventFlags) -> [InputStep] {
        let held = KeyNames.modifierKeys.filter { flags.contains($0.flag) }
        // fn stays with the key itself, because pressed alone it can open something.
        let rest = held.reduce(flags) { $0.subtracting($1.flag) }
        let downs = held.indices.map { index in
            InputStep.keyDown(held[index].code, held[...index].reduce(rest) { $0.union($1.flag) })
        }
        let ups = held.indices.reversed().map { index in
            InputStep.keyUp(held[index].code, held[..<index].reduce(rest) { $0.union($1.flag) })
        }
        let pause: [InputStep] = held.isEmpty ? [] : [.wait(milliseconds: 5)]
        return downs + pause + [.keyDown(key, flags), .wait(milliseconds: 15), .keyUp(key, flags)] + pause + ups
    }
}

public enum DisplaySpace {
    public static func point(_ point: ScreenPoint, on display: CGRect) -> CGPoint {
        // The last thousandth would be one point outside the display.
        CGPoint(
            x: min(display.minX + point.x / 1000 * display.width, display.maxX - 1),
            y: min(display.minY + point.y / 1000 * display.height, display.maxY - 1))
    }

    public static func point(_ point: CGPoint, in display: CGRect) -> ScreenPoint {
        ScreenPoint(
            x: min(max((point.x - display.minX) / display.width * 1000, 0), 1000),
            y: min(max((point.y - display.minY) / display.height * 1000, 0), 1000))
    }
}

/// Keys that sit in the same place on every keyboard, by the names in the contract.
enum KeyNames {
    /// The same combinations as `Shortcut.choices`.
    static let ownShortcuts: [CGEventFlags] = [.maskControl, .maskAlternate, [.maskShift, .maskAlternate]]
    static let modifiers: [String: CGEventFlags] = [
        "cmd": .maskCommand, "command": .maskCommand, "ctrl": .maskControl, "control": .maskControl,
        "alt": .maskAlternate, "option": .maskAlternate, "shift": .maskShift, "fn": .maskSecondaryFn,
    ]
    /// The left one of each, in the order they go down.
    static let modifierKeys: [(code: CGKeyCode, flag: CGEventFlags)] = [
        (55, .maskCommand), (59, .maskControl), (58, .maskAlternate), (56, .maskShift),
    ]
    static let codes: [String: CGKeyCode] = [
        "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "escape": 53, "esc": 53, "f1": 122,
        "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103,
        "f12": 111, "home": 115, "page_up": 116, "pageup": 116, "forward_delete": 117, "end": 119, "page_down": 121,
        "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    ]
}
