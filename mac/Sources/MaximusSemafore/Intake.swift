import Foundation
import MaximusKit
import MaximusLink
import SemaforeClient

/// Reads what the server sends, away from the main thread. A server could otherwise keep the app so busy that Stop comes
/// late. What reaches the main thread is of a known kind, has few pieces, and comes only so often: see ``Allowance``.
enum Intake: Sendable, Equatable {
    case event(WireEvent)
    case closed(CloseReason)
    /// Only for the log.
    case gap(track: String, reason: String), report(code: String)
    case unreadable
    case nothing

    /// The largest message. The contract allows 20,000 characters to type, and 500 for each of two labels. As JSON escapes a
    /// character takes up to 12 bytes, so that is 252,000.
    static let messageBytes = 256 << 10
    /// How many values and names one message may have. The longest list in the contract has 256.
    static let mostPieces = 1000
    /// The bar shows the end of what was said, on one line. Counted in Unicode scalars, as everywhere here: what looks like one
    /// letter can hold any number of them. Some scripts take the main thread 100 ms for 2000.
    static let mostWords = 300
    /// The longest letter that a text may have. Flags and families of emoji have about 10 scalars.
    static let longestLetter = 64
    /// How many joiners and halves of flags a text may have. By the thousand, such emoji take the main thread up to seconds.
    static let mostEmojiParts = 1000

    static func read(_ event: AgentEvent) -> Intake {
        switch event {
        case .appEvent(let event):
            guard WireEvent.topics.contains(event.topic) else { return .nothing }
            var left = mostPieces
            guard let message = MaximusKit.JSONValue(event.data, left: &left) else { return .unreadable }
            return .event(.message(topic: event.topic, message))
        case .inputSpeech(let speech) where speech.trackID == "mic":
            switch speech.state {
            case .started: return .event(.speech(.started, text: ""))
            case .ended: return .event(.speech(.ended, text: ""))
            case .unknown: return .nothing
            }
        case .inputTranscript(let words) where words.trackID == "mic":
            guard !words.isLast else { return .event(.sentenceOver(words.utterance, isCut: words.state != "final")) }
            let text = String(String.UnicodeScalarView(words.text.unicodeScalars.suffix(mostWords)))
            return .event(.speech(.partial, text: text, sentence: words.utterance))
        case .videoRefresh(let refresh) where refresh.trackID == "screen": return .event(.needsWhole)
        case .observationGap(let gap): return .gap(track: gap.trackID, reason: gap.reason)
        case .runtimeError(let error): return .report(code: error.code)
        case .closed(let reason): return .closed(reason)
        default: return .nothing
        }
    }

    /// Roughly how much there is to go through.
    var bytes: Int {
        switch self {
        case .event(.message(_, let message)): message.bytes
        case .event(.speech(_, let text, _)): text.utf8.count
        case .gap(let track, let reason): track.utf8.count + reason.utf8.count
        case .report(let code): code.utf8.count
        // It was too much to go through, so its size is not known.
        case .unreadable: Self.messageBytes
        default: 0
        }
    }
}

/// How much a server may send in a second. What is more waits in the client library, which ends the connection when too
/// much does. An honest server sends far less: a few steps, and words while somebody speaks.
struct Allowance: Sendable {
    static let messages = 200.0
    static let bytes = 1_048_576.0
    /// So many seconds' worth may come at once, such as after the Mac was busy.
    static let burst = 2.0

    private var messagesLeft = messages * burst
    private var bytesLeft = bytes * burst
    private var last: ContinuousClock.Instant

    init(at now: ContinuousClock.Instant) { last = now }

    /// Counts one message, and says how long to wait before the next one is read.
    mutating func take(bytes: Int, at now: ContinuousClock.Instant) -> Duration {
        let seconds = max(0, (now - last) / .seconds(1))
        last = now
        messagesLeft = min(messagesLeft + seconds * Self.messages, Self.messages * Self.burst) - 1
        bytesLeft = min(bytesLeft + seconds * Self.bytes, Self.bytes * Self.burst) - Double(bytes)
        let debt = max(-messagesLeft / Self.messages, -bytesLeft / Self.bytes)
        return debt > 0 ? .seconds(debt) : .zero
    }
}

extension String {
    /// False for a text that no person writes, and that the main thread would need long to show.
    fileprivate var isShowable: Bool {
        // A text of plain letters, which most are.
        if utf8.allSatisfy({ $0 < 0x80 }) { return true }
        var parts = 0
        for letter in self {
            guard letter.unicodeScalars.count <= Intake.longestLetter else { return false }
            parts += letter.unicodeScalars.count { $0 == "\u{200D}" || ("\u{1F1E6}"..."\u{1F1FF}").contains($0) }
        }
        return parts <= Intake.mostEmojiParts
    }
}

extension MaximusKit.JSONValue {
    /// Nothing if there are more values and names in it than are left, or one that the app could not handle. It stops there, so
    /// it takes no longer for more.
    init?(_ theirs: SemaforeClient.JSONValue, left: inout Int) {
        left -= 1
        guard left >= 0 else { return nil }
        switch theirs {
        case .null: self = .null
        case .bool(let value): self = .bool(value)
        case .int(let value): self = .number(Double(value))
        case .double(let value):
            // JSON has no such number, so the core could not be told of it.
            guard value.isFinite else { return nil }
            self = .number(value)
        case .string(let value):
            guard value.isShowable else { return nil }
            self = .string(value)
        case .array(let values):
            var list: [Self] = []
            for value in values {
                guard let value = Self(value, left: &left) else { return nil }
                list.append(value)
            }
            self = .array(list)
        case .object(let values):
            var fields: [String: Self] = [:]
            for (name, value) in values {
                guard let value = Self(value, left: &left) else { return nil }
                fields[name] = value
            }
            self = .object(fields)
        }
    }

    fileprivate var bytes: Int {
        switch self {
        case .null, .bool, .number: 8
        case .string(let text): text.utf8.count
        case .array(let values): values.reduce(8) { $0 + $1.bytes }
        case .object(let fields): fields.reduce(8) { $0 + $1.key.utf8.count + $1.value.bytes }
        }
    }
}
