import Carbon.HIToolbox
import Foundation

/// Where each letter, digit and sign sits on the person's keyboard. The core judges a shortcut by its letters, so the
/// key that is pressed has to give that letter: on a French keyboard, the key where a US keyboard has A gives Q.
struct KeyLayout: Sendable {
    private let plain: [String: CGKeyCode]
    /// Some layouts change while Command is held.
    private let withCommand: [String: CGKeyCode]
    /// The letters themselves, each with the key that gives it alone or with Shift. None that waits for the next letter.
    private let strokes: [String: KeyStroke]
    /// An input method, as for Chinese, makes words of single letters.
    var composes = false

    init(plain: [String: CGKeyCode], withCommand: [String: CGKeyCode]? = nil, strokes: [String: KeyStroke] = [:]) {
        self.plain = plain
        self.withCommand = withCommand ?? plain
        self.strokes = strokes
    }

    /// How this letter is typed. A letter without a key of its own still goes out, in an event that carries it.
    func stroke(for letter: String) -> KeyStroke {
        // Every layout has these in the same place, and leaves them out of its letters.
        if let code: CGKeyCode = [" ": 49, "\t": 48][letter] { return KeyStroke(letter, code: code) }
        return strokes[letter] ?? KeyStroke(letter, code: 0)
    }

    /// Nothing if no single key gives this character. Pressing a near one would do something else.
    func code(for character: String, command: Bool) -> CGKeyCode? { command ? withCommand[character] : plain[character] }

    /// The layout in use now. Nothing if macOS does not describe it, and then no letter is pressed.
    @MainActor static func current() -> KeyLayout {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue() else { return KeyLayout(plain: [:]) }
        var layout = KeyLayout(source)
        layout.composes = isInputMethod(TISCopyCurrentKeyboardInputSource()?.takeRetainedValue())
        return layout
    }

    /// What is not known counts as one, because then the text goes out in a way that both take.
    @MainActor private static func isInputMethod(_ source: TISInputSource?) -> Bool {
        guard let raw = source.flatMap({ TISGetInputSourceProperty($0, kTISPropertyInputSourceType) }) else { return true }
        return Unmanaged<CFString>.fromOpaque(raw).takeUnretainedValue() != kTISTypeKeyboardLayout
    }

    /// macOS allows these questions on the main thread only.
    @MainActor init(_ source: TISInputSource) {
        guard let raw = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData) else {
            self.init(plain: [:])
            return
        }
        let data = Unmanaged<CFData>.fromOpaque(raw).takeUnretainedValue() as Data
        self.init(plain: Self.read(data, modifiers: 0), withCommand: Self.read(data, modifiers: UInt32(cmdKey >> 8)), strokes: Self.strokes(data))
    }

    private static func strokes(_ data: Data) -> [String: KeyStroke] {
        let shifted = letters(data, modifiers: UInt32(shiftKey >> 8), isDeadLeftOut: true).map { ($0, KeyStroke($0, code: $1, flags: .maskShift)) }
        let alone = letters(data, modifiers: 0, isDeadLeftOut: true).map { ($0, KeyStroke($0, code: $1)) }
        return Dictionary(alone + shifted) { first, _ in first }
    }

    private static func read(_ data: Data, modifiers: UInt32) -> [String: CGKeyCode] {
        Dictionary(letters(data, modifiers: modifiers, isDeadLeftOut: false).map { ($0.lowercased(), $1) }) { first, _ in first }
    }

    /// - Parameter isDeadLeftOut: without the keys that wait for the next letter, such as an accent.
    private static func letters(_ data: Data, modifiers: UInt32, isDeadLeftOut: Bool) -> [(String, CGKeyCode)] {
        data.withUnsafeBytes { bytes -> [(String, CGKeyCode)] in
            guard let layout = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return [] }
            var found: [(String, CGKeyCode)] = []
            // The keys of the main block. The number pad comes later and is left out.
            for code in CGKeyCode(0)...50 where ![36, 48, 49].contains(code) {
                var dead: UInt32 = 0
                var length = 0
                var characters = [UniChar](repeating: 0, count: 4)
                let status = UCKeyTranslate(
                    layout, code, UInt16(kUCKeyActionDown), modifiers, UInt32(LMGetKbdType()),
                    isDeadLeftOut ? 0 : OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, characters.count, &length, &characters)
                guard status == noErr, length > 0, !(isDeadLeftOut && dead != 0) else { continue }
                found.append((String(utf16CodeUnits: characters, count: length), code))
            }
            return found
        }
    }

    /// A US keyboard, for tests.
    static let ansi: KeyLayout = {
        let small = ansiKeys.map { ($0, KeyStroke($0, code: $1)) }
        let capital = ansiKeys.filter { $0.key != $0.key.uppercased() }.map { ($0.uppercased(), KeyStroke($0.uppercased(), code: $1, flags: .maskShift)) }
        return KeyLayout(plain: ansiKeys, strokes: Dictionary(uniqueKeysWithValues: small + capital))
    }()
    private static let ansiKeys: [String: CGKeyCode] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
        "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
        "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
        "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    ]
}
