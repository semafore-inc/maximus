import Foundation
import MaximusKit

/// What a person is choosing about the model, in setup or in Settings. Nothing of it counts before it was used.
public struct ModelDraft: Sendable, Equatable {
    /// On a server of the person's own, and not at OpenRouter.
    public var isOwn: Bool
    /// The name of a ``KnownModel``.
    public var hosted: String
    public var own: OwnModel
    /// Only while it is typed. A saved key is never shown again.
    public var key = ""

    public init(_ choice: ModelChoice) {
        switch choice {
        case .hosted(let id): (isOwn, hosted, own) = (false, id, OwnModel())
        case .own(let own): (isOwn, hosted, self.own) = (true, KnownModel.usual.id, own)
        }
    }

    public var hasKey: Bool { !key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    /// What it stands for, however little of it was filled in.
    public var choice: ModelChoice { isOwn ? .own(own) : .hosted(hosted) }

    /// The same, or why it cannot be used, in words for the person.
    public func checked() throws(Unusable) -> (choice: ModelChoice, key: ModelKey?) {
        do {
            let choice = isOwn ? ModelChoice.own(try own.checked()) : .hosted(hosted).usable
            return (choice, hasKey ? try ModelKey(key) : nil)
        } catch let problem as OwnModel.Problem {
            throw Unusable(words: problem.words)
        } catch let problem as ModelKey.Unusable {
            throw Unusable(words: problem.words)
        } catch { throw Unusable(words: "This cannot be used.") }
    }

    public struct Unusable: Error, Sendable, Equatable { public let words: String }

    public static let noKey = "Paste your OpenRouter key first. It pays for the model."
    /// Where a person makes one.
    public static let keyPage = URL(string: "https://openrouter.ai/settings/keys")!
}

extension ModelChoice {
    /// Who gets the pictures, by the name that people know.
    public var place: String {
        switch self {
        case .hosted: "OpenRouter"
        case .own(let own): own.isOnThisMac ? Destination.thisMac.name : own.host
        }
    }
}
