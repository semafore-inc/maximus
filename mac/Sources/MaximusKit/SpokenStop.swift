import Foundation

/// The words that end the work when nothing else is said with them: "stop", "please stop", "no wait, stop", "never mind".
///
/// The server knows the same words, in `hearing.py`. Inside a longer sentence they end nothing: "don't stop" and "stop sharing
/// my screen" are for the server, which reads all of it. English only, like the typed commands.
public enum SpokenStop {
    private static let ends: Set<[String]> = [
        ["stop"], ["stop", "it"], ["stop", "that"], ["cancel"], ["cancel", "it"], ["cancel", "that"], ["never", "mind"], ["nevermind"],
        ["forget", "it"], ["forget", "that"],
    ]
    /// Around those, these change nothing: "okay, stop now".
    private static let polite: Set<String> = ["please", "ok", "okay", "now", "maximus", "hey", "just", "thanks", "um", "uh", "oh"]
    /// Before those, neither do these: "no wait, stop". After them, they take the stop back: "stop, no, go on".
    private static let hesitant: Set<String> = ["no", "nope", "wait", "actually", "sorry", "oops", "hold", "on", "and"]

    /// Whether these words say to stop, and nothing else.
    public static func isOne(_ text: String) -> Bool {
        let letters = text.lowercased().map { $0.isLetter || $0.isNumber || $0 == "'" || $0 == "’" ? $0 : " " }
        let words = String(letters).split(separator: " ").map(String.init).filter { !polite.contains($0) }
        var at = 0, ended = false
        while at < words.count {
            let size = [2, 1].first { at + $0 <= words.count && ends.contains(Array(words[at..<at + $0])) }
            guard size != nil || hesitant.contains(words[at]) else { return false }
            ended = size != nil
            at += size ?? 1
        }
        return ended
    }
}

/// Hears a stop in what this Mac turns into text, and stops like the button, without the server.
///
/// The server gets the same words and ends the request too. But the end of a sentence is known half a second after its last
/// word, and the answer has to come back. A step can run in that time.
///
/// The stop counts from the first unfinished text that has it at its beginning. Words that follow it take it back only if they
/// follow closely, as in "stop sharing my screen". Those of another voice in the room, which the recogniser writes into the same
/// sentence, come later as a rule. A "stop" in the middle of what a television says never begins the sentence, and stops nothing.
@MainActor final class StopWord {
    /// Unfinished words that say only "stop" count once they have stayed so for this long. The next word of "stop sharing my
    /// screen" comes sooner as a rule. If it does not, the person has to say the sentence again, which costs less than a step
    /// that ran after "stop". Together with the time a word takes to be recognised, this is within the 1.5 s for which the
    /// core holds a step after a voice began. Not measured with a real microphone.
    static let pauseMs: UInt64 = 500
    /// If the room has been quiet for this long by then, nobody is saying a next word, and the stop counts at once.
    static let quietMs: UInt64 = 250
    /// A word that begins so long after the "stop" began is not the rest of the same breath: "sharing" begins about 300 ms
    /// after "stop". Not measured with real voices.
    static let apartMs: UInt64 = 600

    private let clock: any SessionClock
    private let quiet: () -> UInt64
    private let stop: () -> Void
    /// Rises whenever what was heard before does not count any more.
    private var round = 0
    private var isWaiting = false

    /// - Parameter quiet: for how long nobody has spoken, in ms.
    init(clock: any SessionClock, quiet: @escaping () -> UInt64 = { 0 }, stop: @escaping () -> Void) {
        (self.clock, self.quiet, self.stop) = (clock, quiet, stop)
    }

    /// - Parameters:
    ///   - text: all of the sentence so far.
    ///   - words: the same with the time at which each began, if that is known.
    ///   - isOver: the sentence has ended, cut off or not.
    ///   - atWork: there was work when the person began to speak. Without it the server answers, as "cancel" may be about the screen.
    ///   - isStill: whether the same sentence is still being said. After the Stop button it is not.
    /// - Returns: whether everything was stopped now. The words need not go anywhere then.
    func heard(_ text: String, words: [Listener.Words.Word] = [], isOver: Bool, atWork: Bool, isStill: @escaping () -> Bool) -> Bool {
        guard atWork, SpokenStop.isOne(text) || Self.beginsWithOne(words) else {
            (round, isWaiting) = (round + 1, false)
            return false
        }
        if isOver {
            (round, isWaiting) = (round + 1, false)
            stop()
            return true
        }
        // A recogniser says the same words again and again, and another voice adds its own. Neither must put the stop off.
        guard !isWaiting else { return false }
        (round, isWaiting) = (round + 1, true)
        let (mine, since) = (round, clock.nowMs)
        let end: @MainActor () -> Void = { [weak self] in
            guard let self, round == mine else { return }
            (round, isWaiting) = (round + 1, false)
            if isStill() { stop() }
        }
        look(mine, until: since + Self.pauseMs, then: end)
        return false
    }

    /// Ends the wait as soon as the room has been quiet for long enough, and at `until` whatever is heard.
    private func look(_ mine: Int, until: UInt64, then end: @escaping @MainActor () -> Void) {
        let next = clock.nowMs + max(20, Self.quietMs - min(quiet(), Self.quietMs))
        guard next < until else { return clock.at(until, end) }
        clock.at(next) { [weak self] in
            guard let self, round == mine else { return }
            if quiet() >= Self.quietMs { end() } else { look(mine, until: until, then: end) }
        }
    }

    /// The first words say only to stop, and the next one began too late to be the rest of that sentence.
    private static func beginsWithOne(_ words: [Listener.Words.Word]) -> Bool {
        (1..<max(1, words.count)).contains { count in
            words[count].at >= words[count - 1].at + apartMs && SpokenStop.isOne(words[..<count].map(\.text).joined(separator: " "))
        }
    }
}
