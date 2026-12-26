import Testing

@testable import MaximusKit

@MainActor struct PlayedSoundTests {
    /// Answers when a test says so, as macOS does from another thread.
    private final class Slow: SoundLooking {
        private(set) var asked: [(Bool) -> Void] = []
        func look(_ reply: @escaping @MainActor (Bool) -> Void) { asked.append(reply) }
        func answer(_ isAloud: Bool) { asked.last?(isAloud) }
    }

    private let clock = ManualClock(), slow = Slow()

    @Test func untilMacOSAnswersItMayBeAloud() {
        let played = PlayedSound(slow, clock: clock)
        #expect(played.isAloud)
        played.watch(true)
        #expect(played.isAloud)
        slow.answer(false)
        #expect(!played.isAloud)
    }

    @Test func anOldAnswerSaysNothing() {
        let played = PlayedSound(slow, clock: clock)
        played.watch(true)
        slow.answer(false)
        clock.advance(by: 100)
        #expect(slow.asked.count == 2)
        clock.advance(by: 200)
        #expect(slow.asked.count == 2 && !played.isAloud, "one question at a time")
        clock.advance(by: 200)
        #expect(played.isAloud)
        slow.answer(false)
        #expect(played.isAloud, "that is what it was a while ago")
        clock.advance(by: 100)
        slow.answer(false)
        #expect(played.isAloud, "something may have been played since then, and still be on its way")
        for _ in 0..<5 {
            clock.advance(by: 100)
            slow.answer(false)
        }
        #expect(!played.isAloud)
    }

    @Test func theEndOfASoundIsStillInTheAir() {
        let played = PlayedSound(slow, clock: clock)
        played.watch(true)
        slow.answer(true)
        clock.advance(by: 100)
        slow.answer(false)
        clock.advance(by: PlayedSound.tailMs - 101)
        slow.answer(false)
        #expect(played.isAloud)
        clock.advance(by: 1)
        #expect(!played.isAloud)
    }

    @Test func withoutAnybodyToAskItMayAlwaysBeAloud() {
        let played = PlayedSound(nil, clock: clock)
        played.watch(true)
        clock.advance(by: 5000)
        #expect(played.isAloud)
    }

    @Test func itStopsLooking() {
        let played = PlayedSound(slow, clock: clock)
        played.watch(true)
        slow.answer(false)
        played.watch(false)
        clock.advance(by: 5000)
        #expect(slow.asked.count == 1)
    }
}
