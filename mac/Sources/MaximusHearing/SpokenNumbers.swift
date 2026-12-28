/// Numbers that were said as words, in digits: "twenty six" is "26". As in `recognisers/alike.py` of the server.
enum SpokenNumbers {
    /// Numbers on both sides of this are two numbers.
    static let pause = ","

    /// The same words, with each spoken number in digits. Numbers that follow each other stay apart.
    static func inDigits(_ words: [String]) -> [String] {
        var (all, at) = ([String](), 0)
        while at < words.count {
            guard let (value, end) = cardinal(words, at) else {
                all.append(words[at])
                at += 1
                continue
            }
            let (after, stop) = afterPoint(words, end)
            all.append(after.isEmpty ? String(value) : "\(value).\(after)")
            at = stop
        }
        return all
    }

    /// Years and numbers that were said in two halves, or digit by digit, in one.
    static func joined(_ words: [String]) -> [String] {
        var (all, waiting) = ([String](), [String]())
        for word in words {
            if word.count <= 2, !word.isEmpty, word.allSatisfy({ $0.isASCII && $0.isNumber }) {
                waiting.append(word)
            } else {
                all += inOne(waiting) + [word]
                waiting = []
            }
        }
        return all + inOne(waiting)
    }

    private static func inOne(_ few: [String]) -> [String] {
        if few.count >= 3, few.allSatisfy({ $0.count == 1 }) { return [few.joined()] }
        var (all, at) = ([String](), 0)
        while at < few.count {
            let isPair = at + 1 < few.count && few[at].count == 2 && few[at + 1].count == 2
            all.append(isPair ? few[at] + few[at + 1] : few[at])
            at += isPair ? 2 : 1
        }
        return all
    }

    /// The number that begins there, and where it ends.
    private static func cardinal(_ words: [String], _ start: Int) -> (value: Int, end: Int)? {
        if let one = ordinal[words[start]] { return (one, start + 1) }
        var (whole, part, at) = (0, 0, start)
        while at < words.count {
            let (word, hasBegun) = (words[at], at > start)
            let isAfterTens = part % 100 >= 20 && part % 10 == 0
            if hasBegun, small[word] ?? ordinal[word] ?? afterTens[word] != nil, !fits(word, part) { break }
            if let few = small[word] {
                part += few
            } else if hasBegun, let last = ordinal[word] {
                return (whole + part + last, at + 1)
            } else if hasBegun, isAfterTens, let last = afterTens[word] {
                return (whole + part + last, at + 1)
            } else if word == "hundred", part < 100 {
                part = max(part, 1) * 100
            } else if let many = large[word], hasBegun {
                (whole, part) = (whole + max(part, 1) * many, 0)
            } else if !(word == "and" && part > 0 && part % 100 == 0 && goesOn(words, at + 1)) {
                break
            }
            at += 1
            // Nobody counts that far, and it must not overflow.
            if whole > 1_000_000_000_000 { break }
        }
        return at > start ? (whole + part, at) : nil
    }

    /// Whether a small number can go on with what was said: "twenty" with "six", but not with "ten".
    private static func fits(_ word: String, _ part: Int) -> Bool {
        let size = [small[word], ordinal[word], afterTens[word]].compactMap { $0 }.first { $0 > 0 } ?? 0
        let hasRoom = part % 100 == 0 || part % 100 >= 20 && part % 10 == 0 && size < 10
        return size > 0 && hasRoom && (part > 0 || small[word] != nil)
    }

    private static func goesOn(_ words: [String], _ at: Int) -> Bool { at < words.count && (small[words[at]] ?? ordinal[words[at]]) != nil }

    /// The digits after "point", and where they end.
    private static func afterPoint(_ words: [String], _ at: Int) -> (digits: String, end: Int) {
        guard at + 1 < words.count, words[at] == "point", small[words[at + 1]] != nil, let first = cardinal(words, at + 1) else { return ("", at) }
        var (digits, end) = (String(first.value), first.end)
        while digits.count == end - at - 1, end < words.count, let next = small[words[end]], next < 10 {
            digits += String(next)
            end += 1
        }
        return (digits, end)
    }

    private static let ones = [
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
        "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
    ]
    private static let tens = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
    private static let small = Dictionary(
        uniqueKeysWithValues: ones.enumerated().map { ($1, $0) } + tens.enumerated().map { ($1, 10 * ($0 + 2)) })
    private static let large = ["thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000]
    /// "First" and "second" are mostly no numbers, so they only count after "twenty" and the like.
    private static let afterTens = ["first": 1, "second": 2, "third": 3]
    private static let ordinal = [
        "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
        "twentieth": 20, "thirtieth": 30,
    ].merging(ones[13...].enumerated().map { ("\($1)th", $0 + 13) }) { $1 }
}
