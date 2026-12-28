import Foundation
import MaximusKit

/// The key for a model, which costs its owner money. It never shows itself, so it cannot end up in a log by accident.
public struct ModelKey: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public enum Unusable: Error, Sendable, Equatable {
        case empty, unreadable

        public var words: String {
            switch self {
            case .empty: "Paste your key first."
            case .unreadable: "This is not a key. A key has no spaces and no line breaks. Please copy it again."
            }
        }
    }

    private let text: String

    public init(_ typed: String) throws(Unusable) {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { throw .empty }
        // What the server takes, too.
        guard text.utf8.count <= 4096, text.utf8.allSatisfy({ (0x21...0x7E).contains($0) }) else { throw .unreadable }
        self.text = text
    }

    /// Only for the Keychain and the server in this app.
    public func reveal() -> String { text }

    public var description: String { "a key, not shown" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: []) }
}

/// What the server in this app has to run with.
public struct LocalWish: Sendable, Equatable {
    public let model: ModelChoice
    public let usdPerDay: Double
    public init(model: ModelChoice, usdPerDay: Double) { (self.model, self.usdPerDay) = (model, usdPerDay) }
}

public enum LocalState: Sendable, Equatable {
    /// Nobody needs it.
    case off
    /// It cannot start before the person has given a key.
    case needsKey
    case starting
    case running
    /// It ended by itself, and starts again after a while.
    case startsAgain
    /// Something has to be put right first. Says what.
    case failed(String)

    public var hasFailed: Bool { if case .failed = self { true } else { false } }

    public static let noServerWords = "This copy of Maximus has no server in it. Build it with start.sh, or get the app that is published."
    public static let needsKeyWords = "Maximus needs your OpenRouter key. Paste it in Settings, under “Model”."

    public var words: String {
        switch self {
        case .off: "Not in use"
        case .needsKey: Self.needsKeyWords
        case .starting: "Starting"
        case .running: "Running"
        case .startsAgain: "It ended by itself. Starting again"
        case .failed(let why): why
        }
    }
}

/// The server that comes with the app. It starts and ends with it, and only this app can use it.
@MainActor public protocol LocalServing: AnyObject {
    /// Can be observed.
    var state: LocalState { get }
    /// The way in for each connection. It waits while the server starts.
    var entry: any ServerEntry { get }
    /// Starts it, starts it anew with another wish, or ends it if there is none.
    func run(_ wish: LocalWish?)
    /// Can be observed. Never the key itself.
    func hasKey(for model: ModelChoice) -> Bool
    /// Keeps the key, or forgets it. A server that runs with the old one starts anew.
    func save(_ key: ModelKey?, for model: ModelChoice) throws
}
