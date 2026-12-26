/// Whether the server understood what was said to its end. It says so only a moment after the speech is over, and nobody waits for
/// that except a message that would go out without a question: the word that is missing may have been "don't".
struct SentenceEnds: Equatable {
    /// The newest sentence that words came for since the person began to speak.
    private var current: UInt64?
    private var isWhole = false
    private var isCut = false
    /// The speech is over, and the server has not said yet whether it understood the end.
    private var waiting: UInt64?

    mutating func begin() { (current, isWhole, isCut) = (nil, false, false) }

    mutating func words(of sentence: UInt64?) {
        if sentence != current { isWhole = false }
        current = sentence
    }

    /// The speech is over.
    /// - Parameter isCut: the app itself broke it off.
    mutating func end(isCut: Bool) -> (isCut: Bool, isUnsure: Bool) {
        let isCut = isCut || self.isCut
        let isUnsure = !isCut && !isWhole && current != nil
        waiting = isUnsure ? current : nil
        begin()
        return (isCut, isUnsure)
    }

    /// The server has said how a sentence ended. Gives what is news about the speech that ended last: whether its end is missing.
    mutating func over(_ sentence: UInt64, isCut: Bool, isSpeaking: Bool) -> Bool? {
        if sentence == waiting {
            waiting = nil
            return isCut
        }
        guard isSpeaking else { return isCut ? true : nil }
        if isCut { self.isCut = true } else if sentence == current { isWhole = true }
        return nil
    }

    /// Nothing more comes, as after Stop or a lost connection.
    mutating func forget() { waiting = nil }
}
