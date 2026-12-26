import Foundation

/// What the person's own words mean while a question shows. Only a sentence that is nothing but a yes is a yes.
public enum ShortAnswer: Sendable, Equatable {
    case yes
    /// - Parameter goesOn: more was said, which is a request of its own.
    case no(goesOn: Bool)
    case other

    /// - Parameter question: the line at the top of the card. "Send it" is a yes only if that is what the card asks.
    /// - Parameter isSpoken: a recogniser can mishear, so a yes then needs one of the clearest words. A no does not: at worst,
    ///   nothing happens.
    public init(_ words: String, to question: String, isSpoken: Bool = false) {
        let words = Self.split(words)
        if Self.hasNo(words) {
            self = .no(goesOn: !Self.rest(of: words, after: Self.noWords + Self.yesWords + Self.verbs(of: question)).isEmpty)
        } else {
            let phrases = Self.yesWords + Self.verbs(of: question)
            // "Thank you" alone agrees to nothing.
            let isClear = isSpoken ? words.contains { Self.clearest.contains($0) } : !Self.rest(of: words, after: []).isEmpty
            let isAnswer = isClear && Self.rest(of: words, after: phrases).isEmpty
            self = isAnswer ? .yes : .other
        }
    }

    /// Whether more is being said than an answer. The first two words decide nothing, because a recogniser often changes them.
    static func isSurelyMore(_ words: String, than question: String) -> Bool {
        let words = split(words)
        let phrases = yesWords + verbs(of: question)
        let left = rest(of: words, after: phrases)
        return words.count > 2 && !left.isEmpty && !phrases.contains { $0.starts(with: left) }
    }

    private static let clearest: Set<String> = ["yes", "yeah", "yep"]
    private static let yesWords = [
        "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "absolutely", "of course", "go ahead", "do it", "do that", "please do", "sounds good", "looks good",
        "thats right", "thats fine", "thats ok", "confirm", "approved",
    ].map(split)
    private static let noWords = ["no", "nope", "nah", "stop", "dont", "do not", "wait", "never", "cancel", "hold on"].map(split)
    private static let fillers = ["please", "thanks", "thank you", "um", "uh", "now", "maximus"].map(split)

    private static func split(_ text: String) -> [String] {
        text.lowercased().replacing("’", with: "").replacing("'", with: "").split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }

    /// "Send it", for a card that begins with "Send" or with "Click “Send”". No other word of the card: it can hold a whole message.
    private static func verbs(of question: String) -> [[String]] {
        let words = split(question)
        let clicks = words.prefix { ["click", "double", "right", "press"].contains($0) }
        return words.prefix(clicks.count + 1).flatMap { [[$0, "it"], [$0, "that"]] }
    }

    private static func hasNo(_ words: [String]) -> Bool {
        words.indices.contains { start in noWords.contains { words[start...].starts(with: $0) } }
    }

    /// What is left after all the phrases that it begins with.
    private static func rest(of words: [String], after phrases: [[String]]) -> [String] {
        var left = words[...]
        let known = (phrases + fillers).sorted { $0.count > $1.count }
        while let phrase = known.first(where: { left.starts(with: $0) }) { left = left.dropFirst(phrase.count) }
        return Array(left)
    }
}
