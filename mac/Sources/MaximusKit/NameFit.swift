import Foundation

/// Whether the words beside a mark mean a control with this name. It only compares: the full names, and what macOS calls that
/// kind of control. No list of words says what counts, because every language and every app has others.
public enum NameFit: Int, Sendable, Comparable {
    /// Also if one of the two is inside the other. "Delete Row" is not "Delete", and nobody can know that "Click Save" is "Save".
    case no
    /// The name, and what macOS calls such a control: "Save button".
    case withKind
    /// The same words, with other punctuation.
    case whole
    case exact

    public static func < (one: NameFit, other: NameFit) -> Bool { one.rawValue < other.rawValue }

    /// - Parameter kinds: what macOS calls this kind of control. Asked only if that could decide.
    public static func of(_ label: String, in words: String, kinds: @autoclosure () -> [String] = []) -> NameFit {
        let fit = compare(label, words, kinds)
        guard fit < .whole else { return fit }
        return quoted(words).contains { compare(label, $0) { [] } >= .whole } ? .whole : fit
    }

    private static func compare(_ label: String, _ words: String, _ kinds: () -> [String]) -> NameFit {
        let (one, other) = (Name(label), Name(words))
        guard !one.text.isEmpty, !other.text.isEmpty else { return .no }
        if one.text == other.text { return .exact }
        // "Zoom +" is not "Zoom -", and "C#" is not "C".
        guard !one.words.isEmpty, !other.words.isEmpty, one.signs == other.signs else { return .no }
        if one.words == other.words { return .whole }
        let (short, long) = one.joined.count < other.joined.count ? (one, other) : (other, one)
        guard long.joined.hasPrefix(short.joined) || long.joined.hasSuffix(short.joined) else { return .no }
        let isKind = kinds().map { Name($0).joined }.contains { !$0.isEmpty && [short.joined + $0, $0 + short.joined].contains(long.joined) }
        return isKind ? .withKind : .no
    }

    /// Whether the words speak of this kind of thing by that name: "the row Lisbon".
    public static func speaks(_ words: String, of kinds: [String], named label: String) -> Bool {
        let (all, name) = (Name(words), Name(label))
        guard !name.words.isEmpty else { return false }
        return kinds.map(Name.init).contains { kind in
            guard !kind.words.isEmpty else { return false }
            return contains(all.words, name.words + kind.words) || contains(all.words, kind.words + name.words)
                || [name.joined + kind.joined, kind.joined + name.joined].contains(all.joined)
        }
    }

    /// What stands in quotation marks. Somebody who writes them means exactly these words.
    public static func quoted(_ words: String) -> [String] {
        [("\"", "\""), ("“", "”"), ("„", "“"), ("«", "»"), ("‹", "›"), ("「", "」")].compactMap { open, close in
            guard let start = words.range(of: open), let end = words.range(of: close, range: start.upperBound..<words.endIndex) else { return nil }
            return String(words[start.upperBound..<end.lowerBound])
        }
    }

    private static func contains(_ long: [String], _ short: [String]) -> Bool {
        long.indices.dropLast(short.count - 1).contains { long[$0...].starts(with: short) }
    }

    /// A name without the differences that nobody means: small and large letters, and spaces.
    private struct Name {
        let text: String
        let words: [String]
        /// Signs that can tell two names apart, such as "+" and "#". Those that only divide a sentence do not, and neither do brackets.
        let signs: [String]
        var joined: String { words.joined() }

        init(_ name: String) {
            let folded = name.folding(options: [.caseInsensitive, .widthInsensitive], locale: nil)
            text = folded.split(whereSeparator: \.isWhitespace).joined(separator: " ")
            words = folded.split { !$0.isLetter && !$0.isNumber }.map(String.init)
            let all = Array(folded)
            signs = all.indices.compactMap { index in
                let isInside = index > 0 && index + 1 < all.count && Self.isInWord(all[index - 1]) && Self.isInWord(all[index + 1])
                return Self.sign(all[index], isInside: isInside)
            }
        }

        private static let dividers: Set<Character> = [".", ",", ":", ";", "!", "?", "…", "'", "\"", "·", "。", "、", "،", "؟", "।"]

        private static func isInWord(_ character: Character) -> Bool { character.isLetter || character.isNumber }

        /// - Parameter isInside: a dash there only joins two words, as in "check-in".
        private static func sign(_ character: Character, isInside: Bool) -> String? {
            guard !isInWord(character), !character.isWhitespace, !dividers.contains(character), let first = character.unicodeScalars.first else { return nil }
            switch first.properties.generalCategory {
            case .openPunctuation, .closePunctuation, .initialPunctuation, .finalPunctuation, .control, .format: return nil
            // All dashes look the same to a model, and so does a minus.
            case .dashPunctuation: return isInside ? nil : "-"
            default: return first == "\u{2212}" ? "-" : String(character)
            }
        }
    }
}
