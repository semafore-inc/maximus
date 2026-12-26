import ApplicationServices
import Foundation
import MaximusKit

/// Some words inside a longer text, such as one word of a letter.
struct MarkWords: Equatable {
    /// Where they are in the whole text, counted as Accessibility counts.
    let range: NSRange
    let text: String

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

    /// The words in what an element says or holds. Never in a password field, and nothing of it is kept but the words of the mark.
    static func all(_ terms: [String], in element: Element) -> [MarkWords] {
        guard !terms.isEmpty, let (text, start) = text(of: element) else { return [] }
        return places(of: terms, in: text).map { place in
            MarkWords(range: NSRange(location: start + place.location, length: place.length), text: (text as NSString).substring(with: place))
        }
    }

    /// - Returns: the text, and where in the whole one it begins.
    private static func text(of element: Element) -> (String, Int)? {
        guard element.role == "AXStaticText" else {
            guard element.isSecret == false else { return nil }
            if let count = element.value(kAXNumberOfCharactersAttribute) as? Int, count > longest {
                guard let shown = element.node.shownCharacters(), shown.length <= longest, let part = element.node.characters(in: shown) else { return nil }
                return (part, shown.location)
            }
            return (try? element.readOpenText()).flatMap { $0 }.map { ($0, 0) }
        }
        return element.string(kAXValueAttribute).flatMap { $0.utf16.count <= longest ? ($0, 0) : nil }
    }

    func frame(in element: Element) -> CGRect? {
        guard let frame = element.node.frame(of: range), frame.width > 0, frame.height > 0 else { return nil }
        return frame
    }

    /// The same words after the text around them has changed. Nothing if they are not there any more.
    func now(in element: Element) -> MarkWords? {
        if element.isSecret != false, element.role != "AXStaticText" { return nil }
        if element.node.characters(in: range) == text { return self }
        return Self.all([text], in: element).min { abs($0.range.location - range.location) < abs($1.range.location - range.location) }
    }
}

extension RealNode {
    func frame(of range: NSRange) -> CGRect? {
        guard let value = answer(kAXBoundsForRangeParameterizedAttribute, for: range), CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        var frame = CGRect.zero
        return AXValueGetValue(value as! AXValue, .cgRect, &frame) ? frame : nil
    }

    func characters(in range: NSRange) -> String? {
        if let text = answer(kAXStringForRangeParameterizedAttribute, for: range) as? String { return text }
        // Plain words often tell only all of them.
        guard let text = (try? read(kAXValueAttribute)) as? NSString, range.location + range.length <= text.length else { return nil }
        return text.substring(with: range)
    }

    func shownCharacters() -> NSRange? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(ax, kAXVisibleCharacterRangeAttribute as CFString, &value) == .success, let value,
            CFGetTypeID(value) == AXValueGetTypeID()
        else { return nil }
        var range = CFRange()
        return AXValueGetValue(value as! AXValue, .cfRange, &range) ? NSRange(location: range.location, length: range.length) : nil
    }

    private func answer(_ question: String, for range: NSRange) -> CFTypeRef? {
        var asked = CFRange(location: range.location, length: range.length)
        guard let asked = AXValueCreate(.cfRange, &asked) else { return nil }
        var value: CFTypeRef?
        return AXUIElementCopyParameterizedAttributeValue(ax, question as CFString, asked, &value) == .success ? value : nil
    }
}
