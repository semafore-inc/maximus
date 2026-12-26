import Foundation

/// Holds back what is said while a question shows, until it is known whether it answers the question.
///
/// A plain yes or no goes nowhere else: the core takes a yes back as soon as somebody speaks, and the server would take it for a
/// new request. Everything else leaves whole and in order.
@MainActor final class AnswerEar {
    /// Two seconds of speaking, and the half second of quiet until that is over. Nobody says yes or no any slower.
    static let most = 40_000
    /// From before the first word, 200 ms.
    static let before = 3_200
    static let longestWaitMs: UInt64 = 1000

    private struct Sentence {
        let question: Approval
        var saidNo = false
        /// Goes up when the person speaks on, so that an earlier end does not count.
        var turn = 0
        var isEnding = false
        /// The question went away since the person began, or has to be read again. Even if the same one is back by the end, a yes is none.
        var isTooOld = false
        /// How much of it came while the person spoke.
        var spoken = 0
        /// The Mac played something meanwhile, so it may be nobody's yes.
        var wasPlayed = false
    }

    private let hearing: any WordHearing
    private let clock: any SessionClock
    private let isAloud: () -> Bool
    private let send: ([Float]) -> Void
    private let answer: (Approval, Bool) -> Void
    private var question: Approval?
    private var held: [Float] = []
    private var sentence: Sentence?
    /// This sentence is no answer, or began before the question could be read.
    private var isLetThrough = false
    private var sentences = 0

    /// - Parameter isAloud: the microphone may hear what this Mac plays.
    init(
        _ hearing: any WordHearing, clock: any SessionClock, isAloud: @escaping () -> Bool, send: @escaping ([Float]) -> Void,
        answer: @escaping (Approval, Bool) -> Void
    ) {
        (self.hearing, self.clock, self.isAloud, self.send, self.answer) = (hearing, clock, isAloud, send, answer)
        hearing.onWords = { [weak self] in self?.heard($0.text) }
    }

    var isReady: Bool { hearing.isReady }

    /// - Parameter question: the one that can be answered now.
    func ask(_ question: Approval?, isSpeaking: Bool) {
        if question != nil, self.question == nil, sentence == nil { isLetThrough = isSpeaking }
        self.question = question
        if question == nil { sentence?.isTooOld = true }
        if question == nil, sentence == nil { letGo(isSpeaking: false) }
    }

    /// What was said is given up, as after Stop. It is not sent either.
    func forget() {
        (held, sentence, isLetThrough) = ([], nil, false)
        sentences += 1
        hearing.stop()
    }

    func take(_ samples: [Float], isSpeaking: Bool) {
        if sentence != nil { return follow(samples, isSpeaking: isSpeaking) }
        if isLetThrough, !isSpeaking { isLetThrough = false }
        // Once it is ready again, it would only hear the end of this sentence.
        if !isReady, isSpeaking { isLetThrough = true }
        guard let question, isReady, !isLetThrough else {
            let words = held + samples
            held = []
            return send(words)
        }
        held += samples
        guard isSpeaking else {
            let old = held.count - Self.before
            if old > 0 {
                send(Array(held.prefix(old)))
                held.removeFirst(old)
            }
            return
        }
        sentence = Sentence(question: question, spoken: samples.count, wasPlayed: isAloud())
        sentences += 1
        // Always anew. Since the question came, the recogniser may have been let go of, or have ended and started again.
        hearing.start()
        hearing.hear(held)
    }

    private func follow(_ samples: [Float], isSpeaking: Bool) {
        held += samples
        hearing.hear(samples)
        if isAloud() { sentence?.wasPlayed = true }
        if isSpeaking {
            sentence?.spoken += samples.count
            guard sentence.map({ $0.spoken <= Self.most }) == true else { return letGo(isSpeaking: true) }
            if sentence?.isEnding == true { sentence?.turn += 1 }
            sentence?.isEnding = false
        } else if sentence?.isEnding == false {
            end()
        }
    }

    private func end() {
        sentence?.isEnding = true
        let (number, turn) = (sentences, sentence?.turn)
        let isSame = { [weak self] in self.map { $0.sentences == number && $0.sentence != nil && $0.sentence?.turn == turn } ?? false }
        hearing.finish { [weak self] in if isSame() { self?.decide($0) } }
        clock.at(clock.nowMs + Self.longestWaitMs) { [weak self] in if isSame() { self?.letGo(isSpeaking: false) } }
    }

    private func heard(_ words: String) {
        guard let sentence else { return }
        if case .no = ShortAnswer(words, to: sentence.question.summary, isSpoken: true) {
            // The step that it is about may have begun. The core takes a yes back once it hears of the words.
            return question == sentence.question || sentence.saidNo ? sayNo() : letGo(isSpeaking: true)
        }
        if ShortAnswer.isSurelyMore(words, than: sentence.question.summary) { letGo(isSpeaking: true) }
    }

    /// Only to the question that showed when the person began. If another took its place, the words belong to neither.
    private func sayNo() {
        guard let about = sentence?.question, sentence?.saidNo == false, question == about else { return }
        sentence?.saidNo = true
        answer(about, false)
    }

    private func decide(_ words: HeardWords) {
        guard let about = sentence?.question else { return }
        if words.isCut { return letGo(isSpeaking: false) }
        switch ShortAnswer(words.text, to: about.summary, isSpoken: true) {
        case .yes:
            let counts = question == about && sentence?.isTooOld == false && sentence?.wasPlayed == false && !isAloud()
            done()
            if counts { answer(about, true) }
        case .no(let goesOn):
            sayNo()
            // Nobody took the no, so it may be about a step that began a moment ago.
            if goesOn || sentence?.saidNo == false { letGo(isSpeaking: false) } else { done() }
        case .other: letGo(isSpeaking: false)
        }
    }

    private func done() {
        (held, sentence) = ([], nil)
        hearing.stop()
    }

    private func letGo(isSpeaking: Bool) {
        let words = held
        isLetThrough = isSpeaking
        done()
        if !words.isEmpty { send(words) }
    }
}
