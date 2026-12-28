import Foundation

/// Turns what the microphone hears into sentences of text, with a recogniser on this Mac. No sound goes any further.
///
/// Most sentences are requests, and their words leave while the person still speaks. While a question can be answered, a sentence
/// is held back until it is known whether it is the answer. A plain yes or no goes nowhere else: the core takes a yes back as soon as
/// somebody speaks, and the server would take it for a new request.
@MainActor final class Listener {
    struct Words: Equatable {
        struct Word: Equatable {
            let text: String
            /// When it began, on the clock of the app.
            let at: UInt64
        }
        /// Never used for another sentence.
        let sentence: String
        let text: String
        let words: [Word]
        /// The end is missing, so this can mean the opposite of what was said.
        let isCut: Bool
        /// All of it was heard, but nobody can tell what it asks for.
        var isUnclear = false
    }
    enum News: Equatable {
        /// Somebody speaks. It comes before the first word, and `over` follows, unless all is forgotten.
        case began(sentence: String)
        /// All of the sentence so far.
        case words(Words)
        case over(Words)
        case answer(Approval, yes: Bool)
        /// Somebody spoke while a question could be answered, and no word of it was recognised. Nobody else was told.
        case lost
    }

    /// Sound that waits for the recogniser to start, 9 s. It takes no more than 10 s at once.
    nonisolated static let most = 144_000
    /// The recogniser is nearly always done within a third of a second.
    static let longestWaitMs: UInt64 = 3000
    /// A word that began so long ago is over, and so is the pause after it.
    static let wordMs: UInt64 = 600
    /// As long as Semafore hears one sentence, 60 s. A video may never pause, and the recogniser may have ended without a word.
    static let longest = 960_000
    /// A server takes 8000 characters.
    static let mostText = 6000

    private struct Sentence {
        let name: String
        /// When the first bit of its sound was made.
        var beganAt: UInt64
        /// It is held back, because it may be the answer to this.
        var question: Approval?
        /// The question went away since the person began, or has to be read again. Even if the same one is back by the end, a yes is none.
        var isTooOld = false
        var saidNo = false
        /// The Mac played something meanwhile, the question was out of sight, or the beginning is missing. So it may be nobody's yes.
        var isDoubtful = false
        var isAnnounced = false
        /// The recogniser gets nothing more of it, and is asked for the end.
        var isEnding = false
        /// What the recogniser did not get yet.
        var waiting: [Float] = []
        /// How much of it came here.
        var count = 0
        var hasStarted = false
        var heard = HeardWords("")
        /// When its text was last another one.
        var changedAt: UInt64 = 0
    }

    private let hearing: any WordHearing
    private let clock: any SessionClock
    private let isDoubtful: () -> Bool
    private let tell: (News) -> Void
    /// The one that can be answered now.
    private var question: Approval?
    private var sentence: Sentence?
    /// The person has gone on before the recogniser was done with the last one.
    private var next: Sentence?
    /// The newest sound that belongs to no sentence yet.
    private var recent: [Float] = []
    private var count = 0
    /// The last sentence did not come back whole. Nothing says that the next one will.
    private var hasFailed = false
    /// A sentence had to be cut without a pause. Whatever follows at once is the rest of it, and only its end might say yes.
    private var isRest = false
    /// Sound since somebody last spoke, for a caller that does not say how long it has been quiet.
    private var still = 0

    /// - Parameter isDoubtful: a yes that is heard now may be no answer. The microphone may hear what this Mac plays, or nobody
    ///   sees the question. A no counts all the same.
    init(_ hearing: any WordHearing, clock: any SessionClock, isDoubtful: @escaping () -> Bool, tell: @escaping (News) -> Void) {
        (self.hearing, self.clock, self.isDoubtful, self.tell) = (hearing, clock, isDoubtful, tell)
        hearing.onWords = { [weak self] in self?.heard($0) }
    }

    var isReady: Bool { hearing.isReady }

    /// Whether a yes can be offered. After a failure, not until the recogniser gave words again or was started again.
    var canBeOffered: Bool { isReady && !hasFailed }

    /// Called as long as the microphone is on, also when nothing of it comes here. One that was away is a new one when it is back.
    func lookForNewRecogniser() { if !isReady { hasFailed = false } }

    /// The microphone went off, and the recogniser with it.
    func expectNewRecogniser() { hasFailed = false }

    /// - Parameter question: the one that can be answered from now on. Only a sentence that begins after this can be the answer.
    func ask(_ question: Approval?) {
        // What was said softly before that must not come along with what follows, and answer it.
        if question != nil, question != self.question, next == nil { recent = [] }
        self.question = question
        guard question == nil else { return }
        sentence?.isTooOld = true
        next?.isTooOld = true
    }

    /// The person went on after the sentence that is being recognised.
    var hasMore: Bool { next != nil }

    /// What is being said is given up, as after Stop. Nothing more comes of it.
    func forget() {
        (sentence, next, recent, isRest) = (nil, nil, [], false)
        hearing.stop()
    }

    /// - Parameters:
    ///   - isSpeaking: somebody speaks, or did less than half a second ago.
    ///   - isSure: it has lasted too long for a knock.
    ///   - quietMs: for how long nobody has spoken. Without it, only that it is half a second or more is known from `isSpeaking`.
    func take(_ samples: [Float], isSpeaking: Bool, isSure: Bool, quietMs: UInt64? = nil) {
        still = isSpeaking ? 0 : still + samples.count
        let quiet = quietMs ?? (isSpeaking ? 0 : Endpoint.usualMs + UInt64(still) * 1000 / 16_000)
        // A sentence can end before half a second of quiet. The rest of that quiet is no new speech.
        let isNew = isSpeaking && quiet < Endpoint.closedMs
        if sentence == nil || sentence?.isEnding == true {
            recent += samples
            if !isNew { isRest = false }
            let goesOn = isNew && next == nil
            if goesOn { next = new() }
            if next == nil { recent = recent.suffix(SoundBefore.here) }
            doubt()
            // It may be a "stop", and nothing hears it before the last sentence is done.
            if goesOn, sentence != nil { hearing.hurry() }
            guard sentence == nil else { return }
            begin()
        } else {
            feed(samples)
        }
        doubt()
        follow(isSpeaking: isSpeaking, isSure: isSure, quiet: quiet)
    }

    private func doubt() {
        guard sentence?.question != nil || next?.question != nil, isDoubtful() else { return }
        sentence?.isDoubtful = true
        next?.isDoubtful = true
    }

    private func new() -> Sentence {
        count += 1
        // The card does not offer it while the recogniser is away.
        defer { isRest = false }
        return Sentence(name: "u\(count)", beganAt: clock.nowMs, question: isReady ? question : nil, isDoubtful: isRest)
    }

    private func begin() {
        guard let next else { return }
        let sound = recent
        (sentence, self.next, recent) = (next, nil, [])
        feed(sound)
    }

    private func feed(_ samples: [Float]) {
        sentence?.waiting += samples
        sentence?.count += samples.count
        guard let now = sentence else { return }
        // Sound can come late, but never early. So the earliest time that fits any of it is the best.
        let length = UInt64(now.count) * 1000 / 16_000
        sentence?.beganAt = min(now.beganAt, clock.nowMs - min(length, clock.nowMs))
        guard hearing.isReady else {
            // It has ended, and another one would not know the beginning.
            if now.hasStarted || now.waiting.count > Self.most { breakOff() }
            return
        }
        guard now.waiting.count <= Self.most else { return breakOff() }
        if !now.hasStarted { hearing.start() }
        sentence?.hasStarted = true
        sentence?.waiting = []
        hearing.hear(now.waiting)
    }

    /// The sentence is over once it has been quiet for as long as its words ask for: see `Endpoint`.
    private func follow(isSpeaking: Bool, isSure: Bool, quiet: UInt64) {
        if isSure { announce() }
        guard let now = sentence, now.hasStarted else { return }
        guard now.count < Self.longest else {
            isRest = isSpeaking
            return finish()
        }
        let pause = Endpoint.pauseMs(after: now.heard.text)
        guard quiet >= pause else { return }
        // Somebody who speaks softly is not heard by loudness alone.
        if let last = now.heard.words.last, clock.nowMs < time(of: last, in: now) + Self.wordMs { return }
        // An early end needs a text that the recogniser has stopped writing.
        if pause < Endpoint.usualMs, clock.nowMs < now.changedAt + Endpoint.settledMs { return }
        finish()
    }

    private func finish() {
        sentence?.isEnding = true
        let name = sentence?.name
        let isSame = { [weak self] in self?.sentence?.name == name && name != nil }
        hearing.finish { [weak self] in if isSame() { self?.end($0) } }
        clock.at(clock.nowMs + Self.longestWaitMs) { [weak self] in if isSame() { self?.breakOff() } }
    }

    // MARK: Words

    private func heard(_ words: HeardWords) {
        guard let now = sentence, now.hasStarted, words.hasWord else { return }
        hasFailed = false
        guard words.text.utf8.count <= Self.mostText else { return breakOff() }
        if words.text != now.heard.text { sentence?.changedAt = clock.nowMs }
        sentence?.heard = words
        guard let question = now.question else {
            announce()
            return tell(.words(made(of: words, in: now)))
        }
        if case .no = ShortAnswer(words.text, to: question.summary, isSpoken: true) {
            // The step that it is about may have begun. The core takes a yes back once it hears of the words.
            return now.saidNo || self.question == question ? sayNo() : letGo()
        }
        if ShortAnswer.isSurelyMore(words.text, than: question.summary) { letGo() }
    }

    /// The sentence is a request after all, and not an answer.
    private func letGo() {
        sentence?.question = nil
        guard let now = sentence else { return }
        announce()
        if !now.isEnding { tell(.words(made(of: now.heard, in: now))) }
    }

    private func announce() {
        guard let now = sentence, now.question == nil, !now.isAnnounced else { return }
        sentence?.isAnnounced = true
        tell(.began(sentence: now.name))
    }

    /// Only to the question that showed when the person began. If another took its place, the words belong to neither.
    private func sayNo() {
        guard let now = sentence, let about = now.question, !now.saidNo, question == about else { return }
        sentence?.saidNo = true
        tell(.answer(about, yes: false))
    }

    // MARK: The end

    private func breakOff() {
        guard let heard = sentence?.heard else { return }
        end(HeardWords(heard.text, words: heard.words, isCut: true))
    }

    private func end(_ heard: HeardWords) {
        // Without any word, nothing was said, and the server gets an empty text. It would take a mark for something that was said.
        let words = heard.hasWord ? heard : HeardWords("", isCut: heard.isCut, isUnclear: heard.isUnclear)
        sentence?.isEnding = true
        hasFailed = words.isCut
        guard let about = sentence?.question else { return close(words) }
        // Nobody knows what was missed.
        if words.isCut { return close(words) }
        let answer = ShortAnswer(words.text, to: about.summary, isSpoken: true)
        // Hearing it again must not agree to a step. Then what was heard first counts.
        if let first = words.first, answer == .yes, ShortAnswer(first, to: about.summary, isSpoken: true) != .yes { return end(HeardWords(first)) }
        switch answer {
        // "Yes", a pause, "but not that": what is being said now may take it back.
        case .yes where next == nil:
            let counts = question == about && sentence?.isTooOld == false && sentence?.isDoubtful == false && !isDoubtful()
            goOn()
            if counts { tell(.answer(about, yes: true)) }
        case .yes: close(words)
        case .no(let goesOn):
            sayNo()
            // Nobody took the no, so it may be about a step that began a moment ago.
            if goesOn || sentence?.saidNo == false { close(words) } else { goOn() }
        case .other: close(words)
        }
    }

    /// The end of a request.
    private func close(_ words: HeardWords) {
        guard let now = sentence else { return }
        if words.text.isEmpty, !now.isAnnounced, now.question != nil || !words.isUnclear {
            // What follows would be the rest of it, and only its end might say yes.
            if words.isCut, now.question != nil { tell(.lost) }
            // Otherwise it was a noise that nobody was told of, too short for a word.
            if sentence?.name == now.name { goOn() }
            return
        }
        letGo()
        // Whoever was told may have forgotten all.
        guard sentence?.name == now.name else { return }
        tell(.over(made(of: words, in: now)))
        if sentence?.name == now.name { goOn() }
    }

    private func goOn() {
        sentence = nil
        hearing.stop()
        if next != nil {
            begin()
        } else {
            recent = recent.suffix(SoundBefore.here)
        }
    }

    private func made(of heard: HeardWords, in sentence: Sentence) -> Words {
        let words = heard.words.map { Words.Word(text: $0.text, at: time(of: $0, in: sentence)) }
        return Words(sentence: sentence.name, text: heard.text, words: words, isCut: heard.isCut, isUnclear: heard.isUnclear)
    }

    private func time(of word: HeardWords.Word, in sentence: Sentence) -> UInt64 {
        sentence.beganAt + UInt64(max(0, word.begin.isFinite ? min(word.begin, 86_400) : 0) * 1000)
    }
}

extension Listener.Words {
    /// The most words with a time that a server takes, and the most characters of one.
    private static let most = (words: 2000, characters: 128)
    /// The client sends no message above 16 KB. That is about 450 words with their times, or less than half a minute of a fast talker.
    private static let mostBytes = 12_000

    /// As the contract wants `maximus.words`. Without times if one of them would not be taken, because then nothing would be.
    func message(epoch: Int, isLast: Bool, isCut: Bool) -> JSONValue {
        var fields: [String: JSONValue] = [
            "v": 1, "epoch": .number(Double(epoch)), "utterance": .string(sentence), "text": .string(text), "final": .bool(isLast),
        ]
        if isLast, isCut { fields["cut"] = true }
        if !words.isEmpty, words.count <= Self.most.words, words.allSatisfy({ (1...Self.most.characters).contains($0.text.count) }) {
            let times = JSONValue.array(words.map { ["w": .string($0.text), "at": .number(Double($0.at))] })
            if text.utf8.count + times.text.utf8.count <= Self.mostBytes { fields["words"] = times }
        }
        return .object(fields)
    }
}
