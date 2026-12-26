import Observation

/// What this Mac needs to recognise speech itself, and that has to be downloaded once.
public enum HearingFilesState: Sendable, Equatable {
    /// This Mac cannot do it, so nothing is offered.
    case impossible
    /// Nothing loads now. After a break, `left` is less than `of`.
    case missing(left: Int64, of: Int64)
    case loading(done: Int64, of: Int64)
    /// Comparing the checksums and unpacking, which takes a few seconds.
    case checking
    case ready
    /// `load` tries again. It goes on where it stopped, and loads what is damaged anew.
    case failed(HearingFilesProblem, left: Int64)
}

public enum HearingFilesProblem: Sendable, Equatable {
    case offline
    case noSpace(needed: Int64)
    /// Not what their makers published, so they are not used.
    case damaged
    /// They are there, but could not be read just now. `load` tries again and loads nothing.
    case unreadable
    case other
}

/// One object for all windows. It goes on loading when they are closed.
@MainActor public protocol HearingFilesLoading: AnyObject, Observable {
    /// Changes at most about five times a second.
    var state: HearingFilesState { get }
    /// The person wants it. It starts, or goes on. If the app quits meanwhile, it goes on by itself at the next start.
    func load()
    /// The person does not want it now. Keeps what is there, and stays like this until they ask again.
    func pause()
}
