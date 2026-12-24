import Foundation

/// Flags for looking at the demo. None of them can turn on the real screen, microphone or input.
struct Options {
    /// Plays the whole story, answers for the person, and quits.
    var autoplay = false
    /// Saves pictures of Maximus's own windows here, drawn by the windows themselves.
    var snapshots: URL?
    /// Draws every window's states to the snapshot folder without showing anything, and quits.
    var renderOnly = false

    var isDemoRun: Bool { autoplay || snapshots != nil || renderOnly }

    static let help = """
        Maximus
          --autoplay            play the practice story from start to finish, then quit
          --snapshots <folder>  save pictures of Maximus's own windows while it plays
          --render              with --snapshots: draw the windows without showing them, then quit
        """

    init(_ arguments: [String]) throws {
        var rest = arguments[...]
        while let next = rest.popFirst() {
            switch next {
            case "--autoplay": autoplay = true
            case "--render": renderOnly = true
            case "--snapshots":
                guard let folder = rest.popFirst() else { throw OptionError.unknown("--snapshots needs a folder") }
                snapshots = URL(fileURLWithPath: folder)
            // macOS and Xcode add flags of their own, such as -NSDocumentRevisionsDebugMode.
            case let other where other.hasPrefix("--"): throw OptionError.unknown(other)
            default: break
            }
        }
        if renderOnly, snapshots == nil { throw OptionError.unknown("--render needs --snapshots") }
    }
}

enum OptionError: Error { case unknown(String) }
