import MaximusKit
import MaximusLink
import Observation

/// The server in the app, without a server and without the person's Keychain. It starts nothing.
@MainActor @Observable public final class PretendLocal: LocalServing {
    public var state = LocalState.off
    public private(set) var wishes: [LocalWish?] = []
    public private(set) var saved: [ModelKey?] = []
    private var keys: Set<String>
    @ObservationIgnored public var refusal: (any Error)?

    /// - Parameter keys: `openrouter`, or the host of a server.
    public init(keys: Set<String> = []) { self.keys = keys }

    private func owner(_ model: ModelChoice) -> String { if case .own(let own) = model { own.origin } else { "openrouter" } }

    public var entry: any ServerEntry { Door() }
    public func run(_ wish: LocalWish?) {
        wishes.append(wish)
        state = wish.map { $0.model.isHosted && !hasKey(for: $0.model) ? .needsKey : .running } ?? .off
    }
    public func hasKey(for model: ModelChoice) -> Bool { keys.contains(owner(model)) }
    public func save(_ key: ModelKey?, for model: ModelChoice) throws {
        if let refusal { throw refusal }
        saved.append(key)
        if key == nil { keys.remove(owner(model)) } else { keys.insert(owner(model)) }
        if let last = wishes.last ?? nil { state = last.model.isHosted && !hasKey(for: last.model) ? .needsKey : .running }
    }

    private struct Door: ServerEntry {
        var isOnThisMac: Bool { true }
        func enter() async throws -> Entrance { throw EntryProblem(.lost("This one is made up")) }
        func turnedAway(status: Int) -> WireEvent { .lost("This one is made up") }
        func hadToWait() {}
        var obstacle: String? { nil }
        func rested() {}
    }
}
