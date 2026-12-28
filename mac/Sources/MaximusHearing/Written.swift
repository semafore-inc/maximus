import Foundation
import MaximusKit

/// One sentence, as it is put together from what NeMo-Speech.cpp 0.4.0 says. `server/src/maximus_server/recognisers/nemo.py` does
/// the same.
struct Written {
    /// How far a word began before the place in the sound that comes with it. The program writes a word down as it ends. Measured
    /// with Nemotron at 160 ms and made-up voices, for words after a pause: median 0.51 s. Only for a word of which the sound
    /// itself says nothing.
    static let behind = 0.45
    /// How long after its end a word is written down: the same measurement, less the length of a short word.
    static let late = 0.2
    /// No word is longer than this.
    static let longest = 1.5
    /// No word is shorter than this, 60 ms.
    static let shortest = 0.06

    /// After a pause, the program finishes a part of the text by itself, and goes on with the next one.
    private var finished = "", part = ""
    /// Where in the sound each word was written down, in seconds. Nil once that is not known of one.
    private var places: [Double]? = []
    private(set) var text = ""
    /// The sound of the sentence, as far as it was given.
    private var sound = Loudness()
    /// Whether this was the last of it.
    private(set) var isOver = false

    var heard: HeardWords {
        let begins = Self.begins(places ?? [], in: sound)
        let words = zip(text.split(whereSeparator: \.isWhitespace), begins).map { HeardWords.Word(String($0), begin: $1) }
        return HeardWords(text, words: words)
    }

    /// The sound that the program gets, in the same order. Its samples are the clock of the words.
    mutating func hear(_ samples: [Float]) { sound.hear(samples) }

    /// When each word began, from where it was written down and where the one before it was. Words that were written down
    /// together share the time between those two places.
    private static func begins(_ places: [Double], in sound: Loudness) -> [Double] {
        guard sound.isKnown else { return places.map { max(0, $0 - behind) } }
        var begins: [Double] = []
        var first = 0
        while first < places.count {
            let place = places[first]
            let count = places[first...].prefix { $0 == place }.count
            let from = began(first == 0 ? nil : places[first - 1], place, in: sound)
            let length = max(0, place - late - from) / Double(count)
            begins += (0..<count).map { from + Double($0) * length }
            first += count
        }
        return begins
    }

    /// When the first of the words began that were written down at `place`, if those before them were written down at `before`.
    private static func began(_ before: Double?, _ place: Double, in sound: Loudness) -> Double {
        // Without a pause, a word begins where the one before it ended.
        let earliest = max(0, place - longest, before.map { $0 - late } ?? 0)
        if let onset = sound.onset(after: earliest, upTo: place - shortest) { return onset }
        // Somebody has been speaking all the time, or too softly to tell.
        return before != nil && sound.isLoud(at: earliest) ? earliest : max(earliest, place - behind)
    }

    /// Whether the text is another one now.
    mutating func take(_ event: [String: Any]) -> Bool {
        let before = text
        switch event["type"] as? String {
        case "conversation.item.input_audio_transcription.delta": part = Self.joined(part, event["delta"] as? String ?? "")
        case "conversation.item.input_audio_transcription.completed":
            finished = Self.trimmed(finished + " " + Self.trimmed(event["transcript"] as? String ?? ""))
            part = ""
        case "input_audio_buffer.committed": isOver = true
        default: break
        }
        text = Self.trimmed(finished + " " + Self.trimmed(part))
        place(before, at: (event["audio_processed"] as? NSNumber)?.doubleValue)
        return text != before
    }

    /// Words that are still there keep their place. New ones at the end belong to the newest sound.
    private mutating func place(_ before: String, at newest: Double?) {
        guard let places, text != before else { return }
        let (old, new) = (Self.bare(before), Self.bare(text))
        let start = zip(old, new).prefix { $0 == $1 }.count
        let end = zip(old.dropFirst(start).reversed(), new.dropFirst(start).reversed()).prefix { $0 == $1 }.count
        let gone = places[start..<(old.count - end)]
        let come = (0..<(new.count - end - start)).map { n in
            n < gone.count ? gone[gone.startIndex + n] : end == 0 ? newest : gone.last ?? places[max(start - 1, 0)]
        }
        let known = come.compactMap { $0 }
        self.places = known.count == come.count ? Array(places[..<start]) + known + Array(places[(old.count - end)...]) : nil
    }

    /// The text only grows until the part is finished, and only then numbers are written as digits. That is so for the models that
    /// write as they listen, such as Nemotron: `CacheStreamRunner` in the source of 0.4.0. If text did change, the whole part would
    /// come again, and nothing would say so. For them, that happens only where a mark for the language is taken out, together with
    /// the space before it.
    private static func joined(_ part: String, _ added: String) -> String {
        let known = String(part.reversed().drop(while: \.isWhitespace).reversed())
        return !known.isEmpty && known != part && added.hasPrefix(known) ? added : part + added
    }

    /// Capitals and commas can come later.
    private static func bare(_ text: String) -> [String] {
        text.split(whereSeparator: \.isWhitespace).map {
            let word = $0.lowercased().filter { $0.isLetter || $0.isNumber }
            return word.isEmpty ? String($0) : word
        }
    }

    private static func trimmed(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
}
