import Foundation

/// One line of a question, as the card shows it.
public struct CardLine: Sendable, Equatable {
    public let name: String
    public let value: String
    /// Something could not be read, or may do more than the sentence says.
    public let isCareful: Bool

    static let careful: Set<String> = ["Careful", "Not read", "Not certain", "May send", "May run"]
    /// The names that the core gives a warning before it puts several of them into one line.
    private static let joined = ["Not read", "Not certain", "May send", "May run", "Runs"]

    public init(_ name: String, _ value: String, isCareful: Bool? = nil) {
        self.name = name
        self.value = value
        self.isCareful = isCareful ?? Self.careful.contains(name)
    }

    /// The warnings that the core put into one line, each by itself again. Every word stays, in its order.
    static func apart(_ all: String) -> [CardLine] {
        var lines: [CardLine] = []
        var (name, rest) = ("Careful", Substring(all))
        if let first = joined.first(where: { rest.hasPrefix("\($0): ") }) { (name, rest) = (first, rest.dropFirst(first.count + 2)) }
        while let next = joined.compactMap({ name in rest.range(of: ". \(name): ").map { (name, $0) } }).min(by: { $0.1.lowerBound < $1.1.lowerBound }) {
            lines.append(CardLine(name, String(rest[..<next.1.lowerBound]), isCareful: true))
            (name, rest) = (next.0, rest[next.1.upperBound...])
        }
        return lines + [CardLine(name, String(rest), isCareful: true)]
    }
}

extension Approval {
    /// What the sentence cannot say, a line for each thing.
    public var cardLines: [CardLine] {
        lines.flatMap { $0.name == "Careful" ? CardLine.apart($0.value) : [CardLine($0.name, $0.value)] }
    }
}
