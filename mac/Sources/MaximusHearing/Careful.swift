/// Which of two texts of the same sound counts.
///
/// The second one is mostly more exact. But a model that hears a sentence again can also drop a part of it, write down something
/// else, or lose the "do not". A step that was refused must never run because of that, so then the first text stays. The same as
/// `server/src/maximus_server/recognisers/careful.py`. No reason ever repeats a word.
enum Careful: Equatable {
    case exact
    case quick(why: String)
    /// The second one refuses something that the first one does not, and cannot take its place. Nobody knows what is not wanted, so
    /// the person has to say it again.
    case neither(why: String)

    init(_ quick: String, _ exact: String) {
        let (first, second) = (Self.plain(quick), Self.plain(exact))
        let hasLost = !Self.missing(first, in: second).isEmpty || Self.hasLostPhrase(quick, exact)
        let wrong = Self.cannotBe(first, second), limited = Self.missing(second, in: first)
        if let why = wrong ?? (hasLost ? "it lost a word that stops or limits" : nil) {
            // In a text that is wrong as a whole, a "skip" that nobody else heard is as much of a warning as a "no".
            let isAtOdds = wrong != nil ? !limited.isEmpty : !limited.isDisjoint(with: Self.refusals)
            self = isAtOdds ? .neither(why: "the two texts do not agree about what is not wanted") : .quick(why: why)
        } else {
            self = Self.refusesAnother(first, second) ? .neither(why: "the two texts do not agree about which thing is not wanted") : .exact
        }
    }

    /// Ways to say the same "no".
    private static let same = ["never": "not", "nope": "no", "nah": "no", "whoa": "wait", "woah": "wait"]
    /// Words that turn a request round. If each text has one that the other lacks, neither can be trusted.
    private static let refusals: Set<String> = [
        "no", "not", "stop", "wait", "cancel", "without", "except", "unless", "undo", "abort", "halt", "hold", "avoid", "nothing", "none",
        "nobody", "neither", "nor", "leave",
    ]
    /// Fewer words than this can all be wrong.
    private static let some = 4
    /// The least share of the words that both have in common.
    private static let alike = 0.3
    /// So many words after a refusal say what is refused.
    private static let reach = 4
    /// From here on, two words may be the same sound: "sent" and "send", "the lead" and "delete".
    private static let soundsLike = 0.6
    private static let small: Set<String> = [
        "a", "an", "and", "at", "do", "for", "from", "in", "is", "it", "me", "my", "of", "on", "or", "our", "that", "the", "them", "then",
        "this", "to", "with", "you",
    ]

    private static func plain(_ text: String) -> [String] { SameWords.of(text).map { same[$0] ?? $0 } }

    private static func isLimit(_ word: String) -> Bool { !Limits.of(word).isEmpty }

    /// The words that stop or limit, and that the other text does not have in their place.
    private static func missing(_ said: [String], in heard: [String]) -> Set<String> {
        Set(zip(said, SameWords.places(of: said, in: heard)).filter { $1 == nil && isLimit($0) }.map(\.0))
    }

    /// Those of several words, such as "hands off". Their words mean nothing one by one.
    private static func hasLostPhrase(_ quick: String, _ exact: String) -> Bool {
        var left = Limits.of(exact)
        return Limits.of(quick).filter { $0.contains(" ") }.contains { phrase in
            guard let at = left.firstIndex(of: phrase) else { return true }
            left.remove(at: at)
            return false
        }
    }

    /// Whether a "not" that both have belongs to something else in the second text. "Send the draft, not the invoice" must not become
    /// "send the invoice, not the draft". A thing with a new spelling is no reason, only one that has changed its side.
    private static func refusesAnother(_ first: [String], _ second: [String]) -> Bool {
        SameWords.places(of: first, in: second).enumerated().contains { n, place in
            guard let place, refusals.contains(first[n]) else { return false }
            return hasMoved(first, n, second, place) || hasMoved(second, place, first, n)
        }
    }

    /// Whether something follows the refusal at `n` that is only before the same refusal at `k`.
    private static func hasMoved(_ one: [String], _ n: Int, _ two: [String], _ k: Int) -> Bool {
        one[(n + 1)...].prefix(reach).contains { word in
            !small.contains(word) && !isLimit(word) && two[..<k].contains(word) && !two[k...].contains(word) && !one[..<n].contains(word)
        }
    }

    /// Why the second text cannot be what was said, if so.
    private static func cannotBe(_ first: [String], _ second: [String]) -> String? {
        if second.isEmpty { return "it heard nothing" }
        if addsRisk(first, second) { return "it adds a step that cannot be undone" }
        if second.count > 2 * first.count + 3 { return "it is much longer" }
        guard first.count >= some else { return nil }
        if 2 * second.count < first.count { return "it is much shorter" }
        let shared = SameWords.places(of: first, in: second).count { $0 != nil }
        return Double(shared) < alike * Double(first.count) ? "it is about something else" : nil
    }

    /// Whether it has a "delete" or the like that nothing in the first text sounds like.
    private static func addsRisk(_ first: [String], _ second: [String]) -> Bool {
        let sounds = first + zip(first, first.dropFirst()).map { $0 + $1 }
        return second.contains { word in Limits.risky.contains(word) && !sounds.contains { likeness(Array(word), Array($0)) >= soundsLike } }
    }

    /// From 0 to 1, by the longest part that both have, and so on at each side of it. What Python's `SequenceMatcher` gives.
    private static func likeness(_ one: [Character], _ two: [Character]) -> Double {
        one.isEmpty && two.isEmpty ? 1 : 2 * Double(matching(one[...], two[...])) / Double(one.count + two.count)
    }

    private static func matching(_ one: ArraySlice<Character>, _ two: ArraySlice<Character>) -> Int {
        var best = (n: one.startIndex, k: two.startIndex, size: 0)
        for n in one.indices {
            for k in two.indices {
                let size = zip(one[n...], two[k...]).prefix { $0 == $1 }.count
                if size > best.size { best = (n, k, size) }
            }
        }
        guard best.size > 0 else { return 0 }
        return best.size + matching(one[..<best.n], two[..<best.k]) + matching(one[(best.n + best.size)...], two[(best.k + best.size)...])
    }
}
