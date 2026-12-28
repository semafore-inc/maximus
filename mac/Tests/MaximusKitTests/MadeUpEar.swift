import Foundation

@testable import MaximusKit

/// Hears only what a test says it hears, and as strictly as the real one: nothing without a sentence that was started, and nothing
/// after its end.
@MainActor final class MadeUpEar: WordHearing {
    var onWords: ((HeardWords) -> Void)?
    /// The program ended, or it is there again. A sentence from before that is lost.
    var isReady = true { didSet { isOpen = false } }
    private(set) var starts = 0, stops = 0, heard = 0
    private var isOpen = false
    private var reply: ((HeardWords) -> Void)?
    /// All that anybody ever waited for, as from a recogniser that answers late.
    private(set) var late: [(HeardWords) -> Void] = []
    var isAsked: Bool { reply != nil }

    func start() { (starts, heard, reply, isOpen) = (starts + 1, 0, nil, isReady) }
    func hear(_ samples: [Float]) { if isOpen, reply == nil { heard += samples.count } }
    func finish(_ reply: @escaping @MainActor (HeardWords) -> Void) {
        guard isOpen else { return reply(HeardWords("", isCut: true)) }
        self.reply = reply
        late.append(reply)
    }
    /// It gives this at once to somebody who goes on, instead of hearing the sentence again.
    var first: String?
    private(set) var hurries = 0
    func hurry() {
        hurries += 1
        if let first { end(first) }
    }
    func stop() { (stops, reply, isOpen) = (stops + 1, nil, false) }

    func end(_ words: String, isCut: Bool = false) { end(HeardWords(words, isCut: isCut)) }
    func end(_ words: HeardWords) {
        let last = reply
        (reply, isOpen) = (nil, false)
        last?(words)
    }
    func says(_ words: String) { if isOpen { onWords?(HeardWords(words)) } }
    /// With the second of the sentence's sound at which each word began.
    func says(_ words: [(String, Double)]) {
        if isOpen { onWords?(HeardWords(words.map(\.0).joined(separator: " "), words: words.map { HeardWords.Word($0.0, begin: $0.1) })) }
    }
}

/// What this Mac plays. A test says so.
@MainActor final class MadeUpSpeakers: SoundLooking {
    var isAloud = false
    /// macOS does not say.
    var isStuck = false
    private(set) var looks = 0
    func look(_ reply: @escaping @MainActor (Bool) -> Void) {
        looks += 1
        if !isStuck { reply(isAloud) }
    }
}
