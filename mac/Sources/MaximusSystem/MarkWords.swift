import ApplicationServices
import Foundation
import MaximusKit

/// Some words inside a longer text, such as one word of a letter.
struct MarkWords: Equatable {
    /// Where they are in the whole text, counted as Accessibility counts.
    let range: NSRange
    let text: String
    /// From their start to the end of the whole text.
    let after: Int

    /// So many places of the same words are looked at. Each one is a question to the app.
    static let mostPlaces = 40
    /// A larger text is read only where it shows.
    private static let longest = 20_000

    // MARK: What is looked for

    /// Said about a word, and no part of it.
    private static let about: Set<String> = [
        "the", "a", "an", "word", "words", "text", "sentence", "line", "here", "this", "is", "das", "der", "die", "wort", "satz", "zeile", "hier", "ist",
    ]

    /// What a mark's text can mean, the most certain first: what is in quotation marks, all of it, and all without "the word".
    static func terms(_ name: String) -> [String] {
        var terms: [String] = []
        for (open, close) in [("\"", "\""), ("“", "”"), ("„", "“"), ("«", "»")] {
            guard let start = name.range(of: open), let end = name.range(of: close, range: start.upperBound..<name.endIndex) else { continue }
            terms.append(String(name[start.upperBound..<end.lowerBound]))
        }
        terms.append(name)
        var words = name.split(whereSeparator: \.isWhitespace).map(String.init)
        func isAbout(_ word: String?) -> Bool { word.map { about.contains($0.lowercased().trimmingCharacters(in: .punctuationCharacters)) } ?? false }
        while words.count > 1, isAbout(words.first) { words.removeFirst() }
        while words.count > 1, isAbout(words.last) { words.removeLast() }
        terms.append(words.joined(separator: " "))
        let edges = CharacterSet(charactersIn: "\"“”„«».,:;!?…").union(.whitespacesAndNewlines)
        return terms.map { $0.trimmingCharacters(in: edges) }.reduce(into: []) { if $1.count > 1, !$0.contains($1) { $0.append($1) } }
    }

    /// Every place where one of the terms stands as whole words. A later term counts only if an earlier one is nowhere.
    static func places(of terms: [String], in text: String) -> [NSRange] {
        let whole = text as NSString
        for term in terms {
            var found: [NSRange] = []
            var from = 0
            while from < whole.length, found.count < mostPlaces {
                let place = whole.range(of: term, options: [.caseInsensitive, .widthInsensitive], range: NSRange(location: from, length: whole.length - from))
                guard place.location != NSNotFound, place.length > 0 else { break }
                if isWhole(place, in: whole) { found.append(place) }
                from = place.location + place.length
            }
            if !found.isEmpty { return found }
        }
        return []
    }

    /// "art" is not a word of "party".
    private static func isWhole(_ place: NSRange, in text: NSString) -> Bool {
        func isLetter(_ index: Int) -> Bool {
            guard index >= 0, index < text.length, let scalar = UnicodeScalar(text.character(at: index)) else { return false }
            return CharacterSet.alphanumerics.contains(scalar)
        }
        let end = place.location + place.length
        return !(isLetter(place.location - 1) && isLetter(place.location)) && !(isLetter(end) && isLetter(end - 1))
    }

    // MARK: Asking the app

    /// A text or the part of it that shows, and where in the whole one it begins.
    private struct Read {
        let text: String
        var start = 0
        /// The length of the whole one.
        let count: Int
        var isWhole: Bool { count == text.utf16.count }
    }

    /// The words in what an element says or holds. Never in a password field, and nothing of it is kept but the words of the mark.
    static func all(_ terms: [String], in element: Element) throws -> [MarkWords] {
        guard !terms.isEmpty, let read = try read(element) else { return [] }
        return all(terms, in: read)
    }

    private static func all(_ terms: [String], in read: Read) -> [MarkWords] {
        places(of: terms, in: read.text).map { place in
            let start = read.start + place.location
            return MarkWords(
                range: NSRange(location: start, length: place.length), text: (read.text as NSString).substring(with: place), after: read.count - start)
        }
    }

    private static func read(_ element: Element) throws -> Read? {
        if element.role == "AXStaticText" {
            return try element.text(kAXValueAttribute).flatMap { $0.utf16.count <= longest ? Read(text: $0, count: $0.utf16.count) : nil }
        }
        guard let isSecret = element.isSecret else { throw NoAnswer() }
        guard !isSecret else { return nil }
        if let count = try element.read(kAXNumberOfCharactersAttribute) as? Int, count > longest {
            guard let shown = try element.node.shownCharacters(), shown.length <= longest, let part = try element.node.characters(in: shown) else { return nil }
            return Read(text: part, start: shown.location, count: count)
        }
        return try element.readOpenText().map { Read(text: $0, count: $0.utf16.count) }
    }

    /// Nothing if the app does not say it, as for some words that do not show.
    func frame(in element: Element) throws -> CGRect? {
        guard let frame = try element.node.frame(of: range), frame.width > 0, frame.height > 0 else { return nil }
        return frame
    }

    enum Now: Equatable {
        case here(MarkWords)
        /// They are not in the part that shows, and the rest of the text is too long to be read.
        case unseen
        case gone
    }

    /// The same words after the text around them has changed. An error means that the app did not answer.
    func now(in element: Element) throws -> Now {
        guard let read = try Self.read(element) else { return .gone }
        // What is written before them moves their start, and what is written after them their distance from the end.
        func miss(_ one: MarkWords) -> Int { min(abs(one.range.location - range.location), abs(one.after - after)) }
        let found = Self.all([text], in: read).min { (miss($0), abs($0.range.location - range.location)) < (miss($1), abs($1.range.location - range.location)) }
        return found.map { .here($0) } ?? (read.isWhole ? .gone : .unseen)
    }
}

extension RealNode {
    func frame(of range: NSRange) throws -> CGRect? {
        guard let value = try answer(kAXBoundsForRangeParameterizedAttribute, for: range), CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        var frame = CGRect.zero
        return AXValueGetValue(value as! AXValue, .cgRect, &frame) ? frame : nil
    }

    func characters(in range: NSRange) throws -> String? { try answer(kAXStringForRangeParameterizedAttribute, for: range) as? String }

    func shownCharacters() throws -> NSRange? {
        var value: CFTypeRef?
        let answer = AXUIElementCopyAttributeValue(ax, kAXVisibleCharacterRangeAttribute as CFString, &value)
        if answer == .cannotComplete { throw NoAnswer() }
        guard answer == .success, let value, CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        var range = CFRange()
        return AXValueGetValue(value as! AXValue, .cfRange, &range) ? NSRange(location: range.location, length: range.length) : nil
    }

    /// Nothing if the app does not know the question. An error if it did not answer in time.
    private func answer(_ question: String, for range: NSRange) throws -> CFTypeRef? {
        var asked = CFRange(location: range.location, length: range.length)
        guard let asked = AXValueCreate(.cfRange, &asked) else { return nil }
        var value: CFTypeRef?
        let answer = AXUIElementCopyParameterizedAttributeValue(ax, question as CFString, asked, &value)
        if answer == .cannotComplete { throw NoAnswer() }
        return answer == .success ? value : nil
    }
}
