/// Cuts long texts into parts that are shown one at a time.
///
/// Laying a text out takes time on the main thread, and Stop waits for it. The time grows with the square of the number of
/// lines and of changes between directions, so a long text can take seconds, and a few parts of it take almost none.
public enum TextParts {
    /// What one part may cost: about 1200 plain letters.
    static let mostCost = 1200
    /// What a row costs even if it is empty.
    static let rowCost = 80
    /// How much of a name is said again where its value goes on.
    static let shortName = 40

    static func cost(of letter: Unicode.Scalar) -> Int {
        switch letter.value {
        case 0x0A...0x0D, 0x85, 0x2028, 0x2029: 8
        // Latin, Greek and Cyrillic, with their punctuation.
        case 0...0x2FF, 0x370...0x52F, 0x2010...0x2027: 1
        // Written from right to left.
        case 0x590...0x8FF, 0xFB1D...0xFDFF, 0xFE70...0xFEFF, 0x10800...0x10FFF, 0x1E800...0x1EFFF: 5
        // Chinese, Japanese, Korean and the other scripts of living languages.
        case 0x900...0x1FFF, 0x3000...0x30FF, 0x4E00...0x9FFF, 0xAC00...0xD7A3: 3
        // Emoji and rare signs. macOS loads the font and the shape of each of them when it is first shown.
        default: 8
        }
    }

    static func cost(of text: some StringProtocol) -> Int { text.unicodeScalars.reduce(0) { $0 + cost(of: $1) } }

    /// All of the text, in order. Put together, the parts are the text again.
    public static func cut(_ text: String) -> [String] { cut(text, room: mostCost, then: mostCost) }

    /// - Parameter room: what the first part may cost, and then the others.
    private static func cut(_ text: String, room: Int, then others: Int) -> [String] {
        var parts: [String] = []
        var rest = text[...]
        var room = room
        while let end = end(of: rest, room: room) {
            parts.append(String(rest[..<end]))
            rest = rest[end...]
            room = others
        }
        return parts + [String(rest)]
    }

    /// Where the part has to end, or nothing if all of it fits. After a line if possible, or else after a word or a letter.
    private static func end(of text: Substring, room: Int) -> String.Index? {
        let letters = text.unicodeScalars
        var (cost, afterLine, afterWord) = (0, String.Index?.none, String.Index?.none)
        var index = letters.startIndex
        while index < letters.endIndex {
            let letter = letters[index]
            cost += Self.cost(of: letter)
            if cost > room { return afterLine ?? afterWord ?? wholeLetter(before: index, in: text) }
            index = letters.index(after: index)
            // A short line at the start is no reason for a short part.
            guard cost > room / 2 else { continue }
            if letter == "\n" { afterLine = index } else if letter == " " { afterWord = index }
        }
        return nil
    }

    /// One letter can consist of thousands of signs, so there is an end to looking for its start.
    private static func wholeLetter(before end: String.Index, in text: Substring) -> String.Index {
        let letters = text.unicodeScalars
        var index = end
        for _ in 0..<64 {
            if index == letters.startIndex { break }
            if index.samePosition(in: text.base) != nil { return index }
            index = letters.index(before: index)
        }
        return end
    }
}

/// A row of an approval, or a piece of one.
public struct PartRow: Sendable, Equatable {
    public let name: String
    public let value: String
    public var isWarning = false
    /// It goes on from the part before.
    public var isContinued = false
    /// The name does, too. Otherwise it is said again, so that the person knows what the value belongs to.
    public var isNameContinued = false

    var cost: Int { TextParts.rowCost + TextParts.cost(of: name) + TextParts.cost(of: value) }
}

extension TextParts {
    /// At least one part, and every row in full.
    static func cut(_ rows: [Detail]) -> [[PartRow]] {
        var (parts, part, room) = ([[PartRow]](), [PartRow](), mostCost)
        for row in rows {
            for piece in pieces(of: row, room: room) {
                if piece.cost > room {
                    parts.append(part)
                    (part, room) = ([], mostCost)
                }
                part.append(piece)
                room -= piece.cost
            }
        }
        return parts + [part]
    }

    /// Each of them fits into a part, and the first one of a long row into what is left of this one, if that is worth it.
    private static func pieces(of row: Detail, room: Int) -> [PartRow] {
        let whole = PartRow(name: row.name, value: row.value, isWarning: row.isWarning)
        guard whole.cost > mostCost else { return [whole] }
        let first = room > mostCost / 2 ? room : mostCost
        // A long name comes first, and then its value.
        guard cost(of: row.name) > mostCost / 4 else {
            let used = rowCost + cost(of: row.name)
            return cut(row.value, room: first - used, then: mostCost - used).enumerated().map {
                PartRow(name: row.name, value: $1, isContinued: $0 > 0)
            }
        }
        let again = shortened(row.name)
        let used = rowCost + cost(of: again)
        let names = cut(row.name, room: first - rowCost, then: mostCost - rowCost).enumerated().map {
            PartRow(name: $1, value: "", isContinued: $0 > 0, isNameContinued: $0 > 0)
        }
        return names + cut(row.value, room: mostCost - used, then: mostCost - used).map { PartRow(name: again, value: $0, isContinued: true) }
    }

    private static func shortened(_ name: String) -> String {
        String(String.UnicodeScalarView(name.unicodeScalars.prefix(shortName))) + "…"
    }
}
