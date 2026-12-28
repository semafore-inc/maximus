import Foundation

/// What the person can do about a request that the server gave up.
public enum NextTry: Sendable, Equatable, CaseIterable {
    /// Maximus goes on from where it stopped.
    case goOn
    /// Maximus only points, and the person does it.
    case showMe
    /// The part that did not work is asked for again, or the whole request if nothing was done.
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
        case .showMe: "Maximus only points at the place where it stopped. You do it yourself"
        case .again: "Sends the same request again, from the start"
        }
    }

    /// What goes to the server for it, as words that the person typed.
    /// - Parameter trail: the steps of the request, so that the server hears what is done and where it stopped.
    public func request(for asked: String, after trail: Trail = Trail()) -> String? {
        // The server reads all of it as the person's own words. So none of it may sound like a wish to do a step twice, such as
        // "again" or "repeat", not even in a "do not repeat". `Trail` keeps that out of the names, too.
        switch self {
        case .goOn:
            let done = trail.doneWords.isEmpty ? nil : "Done so far: \(trail.doneWords)."
            let known = [Self.sentence(asked), done, trail.lookWords].compactMap(\.self).joined(separator: " ")
            return "Go on from where you stopped, and leave out what is done: \(known)"
        case .showMe:
            let place = trail.stuckWords.map { " It stopped at: \($0)." } ?? ""
            return "Show me where to do this. Only point, do not click or type: \(asked)\(place)"
        case .again:
            guard let rest = trail.restWords else { return asked }
            return "Do only what is left of this request: \(Self.sentence(asked)) \(rest)"
        }
    }

    /// The request as a sentence of its own, so that a "don't" in it does not reach the words behind it.
    private static func sentence(_ asked: String) -> String {
        asked.last.map { ".!?…".contains($0) } == true ? asked : "\(asked)."
    }
}

/// A request that the server gave up: what it said about it, and what can be done now.
public struct NotFinished: Sendable, Equatable {
    public let asked: String
    /// What was done and what was not: in the server's words, or from the steps if it said nothing.
    public let message: String
    /// Only what can work now.
    public let offers: [NextTry]

    /// The server gave up without a word, and no step was tried.
    public static let noWord = Trail().sentence

    /// A request would reach the server now. Without that, Try again can only put the words back into the field.
    public let canSend: Bool
    private let wasBegun: Bool

    /// - Parameters:
    ///   - trail: the steps of the request, as the core says they ended.
    ///   - canSend: a request would reach the server now.
    public init(asked: String, reply: String, after trail: Trail = Trail(), canSend: Bool) {
        let said = reply.trimmingCharacters(in: .whitespacesAndNewlines)
        self.asked = asked
        self.canSend = canSend
        wasBegun = trail.restWords != nil
        // The server saw the screen. Without a word from it, the steps say what is known.
        message = said.isEmpty ? trail.sentence : said
        // With nothing said and nothing done, there is nowhere to go on from.
        let hasStart = !said.isEmpty || !trail.done.isEmpty
        offers = NextTry.allCases.filter { $0 == .again || canSend && ($0 == .showMe || hasStart) }
    }

    public func help(_ offer: NextTry) -> String {
        guard offer == .again else { return offer.help }
        if !canSend { return "Puts your words back into the field. Nothing is sent before you press Return" }
        return wasBegun ? "Asks for what is left, and names what is done, so that it is not done twice" : offer.help
    }
}
