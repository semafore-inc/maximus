/// Lets the app in at a server that wants something new for each connection, such as a grant that works once.
public protocol ServerEntry: Sendable {
    /// Asked once for each connection, right before it is made. It may take a while, so that nobody is asked too often.
    /// - Throws: ``EntryProblem``.
    func enter() async throws -> Entrance
    /// What it means that the server turned a connection away, although it had just been let in.
    func turnedAway(status: Int) -> WireEvent
    /// The server let nobody in yet, because it is starting or full. That was no failed attempt.
    func hadToWait()
    /// Waiting does not help: somebody has to do something about the server.
    /// - Parameter code: why, in a word from the platform, for example `app_paused`.
    func cannotStart(code: String?) -> WireEvent
    /// Why there is no way in before anybody is asked, such as a missing sign-in. In words for the person.
    var obstacle: String? { get }
    /// The app ended the last session itself, because nothing was running any more.
    func rested()
}

extension ServerEntry {
    /// For whoever does not run the server themselves.
    public func cannotStart(code: String?) -> WireEvent { .waiting(.cannotStart, askAgain: nil) }
}

/// For one connection.
public struct Entrance: Sendable {
    public let access: ServerAccess
    /// Called once it is open, with the name that the platform gave the session, if it gave one.
    public let opened: @Sendable (String?) async -> Void
    public init(access: ServerAccess, opened: @escaping @Sendable (String?) async -> Void) {
        (self.access, self.opened) = (access, opened)
    }
}

/// Why there is no way in for now: `.lost` to try again by itself, `.refused` to wait for the person.
public struct EntryProblem: Error, Sendable, Equatable {
    public let event: WireEvent
    public init(_ event: WireEvent) { self.event = event }
}
