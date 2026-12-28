/// What the person asked for, so that the bar can name it if nothing came of it. Only in memory, and never in the log.
struct RequestWords {
    private var words = ""
    /// The core gives each thing that the person says or types the next number.
    private var ask = 0
    /// How it was before the newest number.
    private var before = (words: "", ask: 0)

    mutating func number(_ next: Int) {
        guard next > ask else { return }
        before = (words, ask)
        ask = next
    }
    /// The steps of this request. They stay after its end, until the person asks for something else.
    var trail = Trail()

    /// - Parameter goesOn: Maximus still works on what was said before, so this only adds to it.
    mutating func add(_ text: String, goesOn: Bool) {
        let adds = goesOn && !words.isEmpty
        if !adds { trail = Trail() }
        words = adds ? "\(words). \(text)" : text
    }
    /// It was not meant for Maximus.
    mutating func ignored(_ number: Int?) { if number == ask { (words, ask) = before } }
    mutating func end() { words = "" }
    /// Nothing if the person has asked for something else since.
    func failed(_ number: Int?) -> String? { number == ask && !words.isEmpty ? words : nil }
}
