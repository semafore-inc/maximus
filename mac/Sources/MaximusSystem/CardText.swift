import CryptoKit
import Foundation
import MaximusKit

/// Cuts what was read to what a card can hold, and says on the card how much is missing.
enum CardText {
    /// The core refuses to ask about more than 200 entries or 200,000 characters. Its own rows need room too.
    static let mostEntries = 150
    static let mostCharacters = 120_000
    /// For what the control itself holds, which the core counts as well.
    static let longestValue = 50_000

    /// `value` is what the control holds. It is shown in a row of its own, but only up to `longestValue`.
    static func fitted(_ all: [Detail], value: String? = nil) -> [Detail] {
        var (room, shown, count, total) = (mostCharacters, [Detail](), 0, 0)
        for detail in all {
            total += length(detail.name) + length(detail.value)
            guard shown.count < mostEntries, room > 0 else { continue }
            let name = start(detail.name, room)
            let words = start(detail.value, room - length(name))
            room -= length(name) + length(words)
            count += length(name) + length(words)
            shown.append(Detail(name, words))
        }
        let held = value.map(length) ?? 0
        let hidden = total - count + max(0, held - longestValue)
        return hidden == 0 ? all : [.notShown(hidden, of: total + held, code: code(all, value))] + shown
    }

    static func start(_ text: String, _ most: Int) -> String {
        length(text) <= most ? text : String(String.UnicodeScalarView(text.unicodeScalars.prefix(most)))
    }

    /// As the core counts.
    private static func length(_ text: String) -> Int { text.unicodeScalars.count }

    /// Each part goes in with its length, so that no two different lists give the same code.
    private static func code(_ all: [Detail], _ value: String?) -> String {
        var hash = SHA256()
        for part in all.flatMap({ [$0.name, $0.value] }) + [value ?? ""] {
            hash.update(data: Data("\(part.utf8.count):\(part)".utf8))
        }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }
}
