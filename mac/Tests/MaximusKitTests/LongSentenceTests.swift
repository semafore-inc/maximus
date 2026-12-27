import Testing

@testable import MaximusKit

/// A sentence that lasts a minute without a pause is cut there. What follows at once is the rest of it.
@MainActor struct LongSentenceTests {
    private final class Heard { var news: [Listener.News] = [] }

    private let clock = ManualClock(), ear = MadeUpEar(), heard = Heard()
    private let question = Approval(id: "a", digest: "d", summary: "Quit?", details: [])
    private let listener: Listener

    init() {
        listener = Listener(ear, clock: clock, isDoubtful: { false }) { [heard] in heard.news.append($0) }
    }

    private func sound(ms: Int, isSpeaking: Bool) {
        for _ in 0..<(ms / 20) {
            clock.advance(by: 20)
            listener.take([Float](repeating: 0, count: 320), isSpeaking: isSpeaking, isSure: isSpeaking)
        }
    }
    private func say(_ words: String) {
        sound(ms: 400, isSpeaking: true)
        ear.says(words)
        sound(ms: 700, isSpeaking: false)
        ear.end(words)
    }
    /// The question comes while somebody has been speaking for a while.
    private func aMinute() {
        sound(ms: 50_000, isSpeaking: true)
        listener.ask(question)
        sound(ms: 10_000, isSpeaking: true)
        #expect(ear.isAsked)
    }
    private var answers: [Bool] {
        heard.news.compactMap { if case .answer(question, let yes) = $0 { yes } else { nil } }
    }

    @Test func theRestIsNoYes() {
        aMinute()
        sound(ms: 20, isSpeaking: true)
        ear.end("and so on")
        say("yeah")
        #expect(answers.isEmpty)
        say("yes")
        #expect(answers == [true], "the next one is whole")
    }

    @Test func theRestCanStillSayNo() {
        aMinute()
        sound(ms: 20, isSpeaking: true)
        ear.end("and so on")
        say("no")
        #expect(answers == [false])
    }

    @Test func afterAPauseItIsAWholeSentence() {
        aMinute()
        sound(ms: 100, isSpeaking: false)
        ear.end("and so on")
        say("yeah")
        #expect(answers == [true])
    }

    /// After Stop nothing is the rest of anything.
    @Test func whatIsForgottenHasNoRest() {
        aMinute()
        listener.forget()
        say("yeah")
        #expect(answers == [true])
    }
}
