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
@MainActor final class StopWord {
    /// Unfinished words that say only "stop" count once they have stayed so for this long. The next word of "stop sharing my
    /// screen" comes sooner as a rule. If it does not, the person has to say the sentence again, which costs less than a step
    /// that ran after "stop". Together with the time a word takes to be recognised, this is within the 1.5 s for which the
    /// core holds a step after a voice began. Not measured with a real microphone.
    static let pauseMs: UInt64 = 500

    private let clock: any SessionClock
    private let stop: () -> Void
    /// Rises whenever what was heard before does not count any more.
    private var round = 0
    private var isWaiting = false

    init(clock: any SessionClock, stop: @escaping () -> Void) { (self.clock, self.stop) = (clock, stop) }

    /// - Parameters:
    ///   - text: all of the sentence so far.
    ///   - isOver: the sentence has ended, cut off or not.
    ///   - atWork: there was work when the person began to speak. Without it the server answers, as "cancel" may be about the screen.
    ///   - isStill: whether the same sentence is still being said. After the Stop button it is not.
    /// - Returns: whether everything was stopped now. The words need not go anywhere then.
    func heard(_ text: String, isOver: Bool, atWork: Bool, isStill: @escaping () -> Bool) -> Bool {
        guard atWork, SpokenStop.isOne(text) else {
            (round, isWaiting) = (round + 1, false)
            return false
        }
        if isOver {
            (round, isWaiting) = (round + 1, false)
            stop()
            return true
        }
        // A recogniser says the same words again and again. That must not put the stop off.
        guard !isWaiting else { return false }
        (round, isWaiting) = (round + 1, true)
        let mine = round
        clock.at(clock.nowMs + Self.pauseMs) { [weak self] in
            guard let self, round == mine else { return }
            (round, isWaiting) = (round + 1, false)
            if isStill() { stop() }
        }
        return false
    }
}
