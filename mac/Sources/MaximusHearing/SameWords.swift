import Foundation

/// The words of a text, whichever way they are written. One model writes "Q three twenty twenty six", another one "Q3 2026".
/// Both are the same words here. `server/src/maximus_server/recognisers/alike.py` does the same.
enum SameWords {
    /// In lower case, without punctuation, with every number in digits.
    static func of(_ text: String) -> [String] {
        var text = text.precomposedStringWithCompatibilityMapping.lowercased()
        text = Pattern(#"(?<=\d),(?=\d{3}\b)"#).replaced(in: text, by: "")
        for (sign, coins) in [("$", "dollars"), ("€", "euros"), ("£", "pounds")] {
            text = Pattern(NSRegularExpression.escapedPattern(for: sign) + #"\s?(\d+(?:\.\d+)?)"#).replaced(in: text, by: "$1 \(coins)")
        }
        text = text.replacing("%", with: " percent ")
        text = Pattern(#"(?<=[a-z])\.(?=[a-z]{2,})"#).replaced(in: text, by: " dot ")
        text = Pattern(#"(?<![\w.])-(?=[\d.])"#).replaced(in: text, by: " minus ")
        text = Pattern(#"(?<=\d)/(?=\d)"#).replaced(in: text, by: " slash ")
        text = Pattern(#"(?<!\d)\.(?=\d)"#).replaced(in: text, by: " point ")
        return SpokenNumbers.joined(SpokenNumbers.inDigits(split(text))).filter { $0 != SpokenNumbers.pause }
    }

    /// Lower case, with one kind of apostrophe and without other punctuation. Marks above and below letters stay.
    static func plain(_ text: String) -> String {
        let kept = text.lowercased().precomposedStringWithCanonicalMapping.unicodeScalars.map { letter -> Character in
            if apostrophes.contains(letter) { return "'" }
            return letter == "_" || letter.properties.isAlphabetic || CharacterSet.alphanumerics.contains(letter) ? Character(letter) : " "
        }
        return String(kept).split(separator: " ").joined(separator: " ")
    }

    /// For each word of `said`, where the same word is in `heard`, with the fewest changes in between.
    static func places(of said: [String], in heard: [String]) -> [Int?] {
        var rows = [Array(0...heard.count)]
        for (n, one) in said.enumerated() {
            var row = [n + 1]
            for (k, two) in heard.enumerated() { row.append(min(rows[n][k] + (one == two ? 0 : 1), rows[n][k + 1] + 1, row[k] + 1)) }
            rows.append(row)
        }
        var found = [Int?](repeating: nil, count: said.count)
        var (n, k) = (said.count, heard.count)
        while n > 0, k > 0 {
            let isSame = said[n - 1] == heard[k - 1]
            if rows[n][k] == rows[n - 1][k - 1] + (isSame ? 0 : 1) {
                if isSame { found[n - 1] = k - 1 }
                (n, k) = (n - 1, k - 1)
            } else if rows[n][k] == rows[n - 1][k] + 1 {
                n -= 1
            } else {
                k -= 1
            }
        }
        return found
    }

    /// Digits stay apart from letters, as in "Q3".
    private static func split(_ text: String) -> [String] {
        var all: [String] = []
        func add(_ part: Substring) {
            for (n, clause) in part.split(omittingEmptySubsequences: false, whereSeparator: ",;:.!?".contains).enumerated() {
                // Several marks in a row are one pause, and one more changes nothing.
                if n > 0 { all.append(SpokenNumbers.pause) }
                all += plain(String(clause)).split(separator: " ").flatMap { spelled(String($0)) }
            }
        }
        var at = text.startIndex
        for (whole, number) in Pattern(#"(\d+(?:\.\d+)?)(?:(?:st|nd|rd|th)\b)?"#).found(in: text) {
            add(text[at..<whole.lowerBound])
            all.append(String(text[number]))
            at = whole.upperBound
        }
        add(text[at...])
        return all
    }

    private static func spelled(_ word: String) -> [String] {
        if let known = same[word] { return known.split(separator: " ").map(String.init) }
        return word.hasSuffix("n't") ? [String(word.dropLast(3)), "not"].filter { !$0.isEmpty } : [word]
    }

    private static let apostrophes: Set<Unicode.Scalar> = ["'", "`", "’", "‘", "ʼ", "´", "′", "＇"]
    private static let same = [
        "cannot": "can not", "can't": "can not", "won't": "will not", "dont": "do not", "i'll": "i will", "i'm": "i am", "it's": "it is",
        "that's": "that is", "let's": "let us", "ok": "okay",
    ]
}

/// A regular expression that is part of the program, so it is always a right one.
struct Pattern: Sendable {
    private let expression: NSRegularExpression
    init(_ pattern: String) { expression = try! NSRegularExpression(pattern: pattern) }

    func replaced(in text: String, by template: String) -> String {
        expression.stringByReplacingMatches(in: text, range: NSRange(text.startIndex..., in: text), withTemplate: template)
    }

    /// The whole of each match, and its first group, if it has one.
    func found(in text: String) -> [(whole: Range<String.Index>, first: Range<String.Index>)] {
        expression.matches(in: text, range: NSRange(text.startIndex..., in: text)).compactMap { match in
            guard let whole = Range(match.range, in: text) else { return nil }
            return (whole, match.numberOfRanges > 1 ? Range(match.range(at: 1), in: text) ?? whole : whole)
        }
    }
}
