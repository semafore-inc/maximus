import MaximusKit

/// When the words of the second text began, by the words of the first one that they replace. As in `recognisers/times.py` of the
/// server.
enum WordTimes {
    /// Of the last word, whose end nobody knows, in seconds.
    private static let last = 0.3

    /// Words that nobody had heard before share the time of those in their place.
    static func of(_ text: String, before: [HeardWords.Word]) -> [HeardWords.Word] {
        guard !before.isEmpty else { return [] }
        let words = text.split(whereSeparator: \.isWhitespace).map(String.init)
        let places = SameWords.places(of: words.map(SameWords.plain), in: before.map { SameWords.plain($0.text) })
        var (all, new) = ([HeardWords.Word](), [String]())
        var after = 0  // the first old word that is not used yet
        for (word, place) in zip(words, places) {
            guard let place else {
                new.append(word)
                continue
            }
            all += shared(new, before, after, place) + [HeardWords.Word(word, begin: before[place].begin)]
            (new, after) = ([], place + 1)
        }
        return all + shared(new, before, after, before.count)
    }

    /// The new words in the time of the old ones from `start` to `end`, or between two of them.
    private static func shared(_ new: [String], _ old: [HeardWords.Word], _ start: Int, _ end: Int) -> [HeardWords.Word] {
        func began(_ n: Int) -> Double { n < old.count ? old[n].begin : old[old.count - 1].begin + last }
        let from = began(start)
        let length = start < end ? max(0, began(end) - from) / Double(max(1, new.count)) : 0
        return new.enumerated().map { HeardWords.Word($1, begin: from + Double($0) * length) }
    }
}
