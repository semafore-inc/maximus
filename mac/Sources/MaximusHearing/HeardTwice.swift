import Foundation
import MaximusKit

/// One sentence that is heard twice: word by word as it is said, and once more as a whole when it is over. The words show while the
/// person speaks, as before. The second text counts, unless `Careful` knows better, or it fails, or takes too long.
@MainActor final class HeardTwice {
    struct Limits: Sendable {
        /// How much later than the first text the second one may come.
        var patience = Duration.milliseconds(900)
        /// How long both may take together. The app gives a sentence up after 3 s: `Listener.longestWaitMs`.
        var both = Duration.milliseconds(2600)
        /// Of sound that is kept for the second time, 60 s. Nobody would wait for longer speech to be heard again.
        var most = 1_920_000
    }

    private let first: Sentence
    private let again: Again?
    private let limits: Limits
    private let note: (String) -> Void
    private var sound = Data()
    private var isTooLong = false
    private var second: Task<Void, Never>?
    private var late: Task<Void, Never>?
    private var result: Result<String, Again.Failure>?
    private var endedAt = ContinuousClock.now
    /// What was heard first, for as long as the second text may still come.
    private var waiting: (words: HeardWords, since: ContinuousClock.Instant, reply: (HeardWords) -> Void)?
    private var isOver = false
    private var isInHurry = false

    /// - Parameter note: for the log. It never gets a word of what was said.
    init(_ first: Sentence, again: Again?, limits: Limits = .init(), note: @escaping (String) -> Void) {
        (self.first, self.again, self.limits, self.note) = (first, again, limits, note)
    }

    func hear(_ samples: [Float]) {
        first.hear(samples)
        guard again != nil, !isOver, waiting == nil, !isTooLong else { return }
        sound += Sentence.bytes(of: samples)
        if sound.count > limits.most { (isTooLong, sound) = (true, Data()) }
    }

    /// - Parameter hasWords: some were heard already, so the second time can begin at once.
    func finish(hasWords: Bool, _ reply: @escaping (HeardWords) -> Void) {
        // The person went on after the end, so the sentence is not whole: see `Sentence.finish`.
        if let waiting {
            let cut = HeardWords(waiting.words.text, words: waiting.words.words, isCut: true)
            end()
            waiting.reply(cut)
            return reply(cut)
        }
        endedAt = .now
        if hasWords { listenAgain() }
        first.finish { [weak self] in self?.heardOnce($0, reply) }
    }

    /// The person speaks again, and that waits for this sentence. So the first text counts, now or as soon as it is there.
    func hurry() {
        isInHurry = true
        keepFirst("the person went on speaking")
    }

    /// Nobody wants the rest. A `finish` that still waits gets no reply.
    func end() {
        (isOver, waiting, sound) = (true, nil, Data())
        second?.cancel()
        late?.cancel()
        first.end()
    }

    private func listenAgain() {
        guard let again, second == nil, !isOver, !isTooLong, !sound.isEmpty else { return }
        let sound = sound
        self.sound = Data()
        second = Task { [weak self] in
            let result: Result<String, Again.Failure>
            do throws(Again.Failure) { result = .success(try await again.text(of: sound)) } catch { result = .failure(error) }
            guard !Task.isCancelled else { return }
            self?.result = result
            self?.settle()
        }
    }

    private func heardOnce(_ words: HeardWords, _ reply: @escaping (HeardWords) -> Void) {
        guard !isOver else { return reply(words) }
        // A model that must write something invents it, so nothing is not heard again.
        guard again != nil, !words.isCut, words.hasWord else {
            end()
            return reply(words)
        }
        waiting = (words, .now, reply)
        if isInHurry { return hurry() }
        listenAgain()
        guard second != nil else { return keepFirst("the speech was too long to be heard twice") }
        let wait = min(limits.patience, max(.zero, limits.both - endedAt.duration(to: .now)))
        late = Task { [weak self] in
            try? await Task.sleep(for: wait)
            guard !Task.isCancelled else { return }
            // With less time than usual, the first text was the late one.
            if wait == self?.limits.patience { self?.again?.wasLate() }
            self?.keepFirst("it took longer than \(Self.milliseconds(wait)) ms")
        }
        settle()
    }

    /// Once both texts are there.
    private func settle() {
        guard let result, let waiting else { return }
        switch result {
        case .failure(let failure): keepFirst(failure.description)
        case .success(let text):
            switch Careful(waiting.words.text, text) {
            case .quick(let why): keepFirst(why)
            case .neither(let why): answer(HeardWords("", isCut: true, isUnclear: true), "the person is asked to say it again, after \(took): \(why)")
            case .exact:
                let words = HeardWords(text, words: WordTimes.of(text, before: waiting.words.words), first: waiting.words.text)
                answer(words, "the speech was heard twice, which took \(took)")
            }
        }
    }

    private func keepFirst(_ why: String) {
        if let waiting { answer(waiting.words, "the first text of the speech was kept, after \(took): \(why)") }
    }

    private func answer(_ words: HeardWords, _ news: String) {
        guard let reply = waiting?.reply else { return }
        note(news)
        end()
        reply(words)
    }

    /// The first text comes later, too, if both come from the same program. So the time since the end says more.
    private var took: String {
        let since = waiting?.since ?? .now
        return "\(Self.milliseconds(since.duration(to: .now))) ms more, \(Self.milliseconds(endedAt.duration(to: .now))) ms after its end"
    }

    private static func milliseconds(_ time: Duration) -> Int { Int(time / .milliseconds(1)) }
}
