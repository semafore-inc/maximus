@testable import MaximusKit

/// Hears only what a test says it hears.
@MainActor final class MadeUpEar: WordHearing {
    var onWords: ((HeardWords) -> Void)?
    var isReady = true
    private(set) var starts = 0, stops = 0, heard = 0
    private var reply: ((HeardWords) -> Void)?
    /// All that anybody ever waited for, as from a recogniser that answers late.
    private(set) var late: [(HeardWords) -> Void] = []
    var isAsked: Bool { reply != nil }
    func start() { (starts, heard, reply) = (starts + 1, 0, nil) }
    func hear(_ samples: [Float]) { heard += samples.count }
    func finish(_ reply: @escaping @MainActor (HeardWords) -> Void) {
        self.reply = reply
        late.append(reply)
    }
    func stop() { (stops, reply) = (stops + 1, nil) }
    func end(_ words: String, isCut: Bool = false) { end(HeardWords(words, isCut: isCut)) }
    func end(_ words: HeardWords) {
        let last = reply
        reply = nil
        last?(words)
    }
    func says(_ words: String) { onWords?(HeardWords(words)) }
}
