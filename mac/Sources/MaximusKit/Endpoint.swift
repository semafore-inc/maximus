import Foundation

/// How long the quiet after some words has to last before the sentence counts as over.
///
/// The shape of the text decides first: the mark that the recogniser put at its end, and whether it is a whole request of the
/// table in `SimpleRequest`. Small English word lists come second, for words after which a sentence nearly always goes on.
/// Whoever is cut off too early goes on in a new sentence, which the server reads together with the one before.
public enum Endpoint {
    public enum Shape: Sendable, Equatable {
        /// Plainly whole: "Open the settings."
        case closed
        case usual
        /// More is coming: "open the settings and", "set the timer to twenty".
        case open
    }

    static let closedMs: UInt64 = 300
    /// What every sentence waited for before.
    static let usualMs: UInt64 = 500
    /// People think for about a second after "and" or "to". Not measured with real voices.
    static let openMs: UInt64 = 1200
    /// A closed sentence must also have stayed as it is for so long. A recogniser that still writes has not heard the end.
    static let settledMs: UInt64 = 150

    public static func pauseMs(after text: String) -> UInt64 {
        switch shape(of: text) {
        case .closed: closedMs
        case .usual: usualMs
        case .open: openMs
        }
    }

    public static func shape(of text: String) -> Shape {
        let said = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let words = said.split(whereSeparator: \.isWhitespace).map(bare).filter { !$0.isEmpty }
        guard let last = words.last, let mark = said.last else { return .usual }
        if goesOnMarks.contains(mark) || said.hasSuffix("..") { return .open }
        let hasEnd = endMarks.contains(mark)
        // A recogniser writes a full stop at any pause, so the word counts for more than the mark. Both together decide nothing.
        if goesOn.contains(last) || beginsNumber.contains(last) { return hasEnd ? .usual : .open }
        // "Page 2." may become "page 2.5", and "twenty" "twenty five".
        if isNumber(last) { return .usual }
        if hasEnd, words.count > 1 { return .closed }
        return isWholeRequest(said) ? .closed : .usual
    }

    /// A phrase of the table that no longer one begins with: "page down", but not "scroll down", which may go on with "a little".
    private static func isWholeRequest(_ said: String) -> Bool {
        let plain = SimpleRequest.plain(said)
        return SimpleRequest.phrases[plain] != nil && !SimpleRequest.phrases.keys.contains { $0.hasPrefix(plain + " ") }
    }

    private static func isNumber(_ word: String) -> Bool { word.allSatisfy(\.isNumber) || numbers.contains(word) }

    private static func bare(_ word: Substring) -> String { word.lowercased().filter { $0.isLetter || $0.isNumber } }

    private static let endMarks: Set<Character> = [".", "?", "!", "。", "？", "！"]
    private static let goesOnMarks: Set<Character> = [",", ";", ":", "-", "–", "—", "…", "、", "，"]
    /// Words that join, and words that need a thing after them. Not "on", "up" or "in": "scroll up" is whole. And not "um",
    /// which a recogniser also writes for a word that it did not understand.
    private static let goesOn: Set<String> = [
        "and", "or", "but", "then", "so", "because", "if", "when", "while", "the", "a", "an", "to", "of", "for", "from", "with", "at", "by",
        "into", "onto", "about", "than", "between", "not", "dont", "never",
        // Whoever is cut off after one of these has asked for the opposite, or for more than they want.
        "except", "without", "unless", "until", "till",
        "my", "your", "our", "their", "every", "which", "whose", "whether",
    ]
    private static let beginsNumber: Set<String> = [
        "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "point",
    ]
    private static let numbers: Set<String> = [
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
        "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
    ]
}
