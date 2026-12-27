import Foundation

/// What the person can do about a request that the server gave up.
public enum NextTry: Sendable, Equatable, CaseIterable {
    /// Maximus goes on from where it stopped.
    case goOn
    /// Maximus only points, and the person does it.
    case showMe
    /// The words go back into the field, and the person sends them.
    case again

    public var words: String {
        switch self {
        case .goOn: "Continue"
        case .showMe: "Show me where"
        case .again: "Try again"
        }
    }

    public var help: String {
        switch self {
        case .goOn: "Maximus goes on from where it stopped, and does nothing twice"
        case .showMe: "Maximus only points at the place. You do it yourself"
        case .again: "Puts your words back into the field. Nothing is sent before you press Return"
        }
    }

    /// What goes to the server for it. Nothing where the person sends the words themselves.
    public func request(for asked: String) -> String? {
        switch self {
        case .goOn: "Go on from where you stopped, and do not repeat a step that is done: \(asked)"
        case .showMe: "Show me where to do this. Only point, do not click or type: \(asked)"
        case .again: nil
        }
    }
}

/// A request that the server gave up: what it said about it, and what can be done now.
public struct NotFinished: Sendable, Equatable {
    public let asked: String
    /// What was done and what was not, in the server's words.
    public let message: String
    /// Only what can work now.
    public let offers: [NextTry]

    /// The server gave up without a word.
    public static let noWord = "That did not work. Check your screen"

    /// - Parameter canSend: a request would reach the server now.
    public init(asked: String, reply: String, canSend: Bool) {
        let said = reply.trimmingCharacters(in: .whitespacesAndNewlines)
        self.asked = asked
        message = said.isEmpty ? Self.noWord : said
        // Without a word of the server, nobody knows from where to go on.
        offers = NextTry.allCases.filter { $0 == .again || canSend && ($0 == .showMe || !said.isEmpty) }
    }
}
