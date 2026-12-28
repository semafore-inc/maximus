/// How a request is answered: `mode` in `maximus.task`. It only changes what the bar says, and permits nothing.
public enum RequestMode: String, Sendable, CaseIterable {
    case carryOut = "do"
    /// Maximus explains and points.
    case show
    /// The person does it, and Maximus points at each next control.
    case help
    /// Maximus says when something has happened on the screen.
    case watch

    /// Anything unknown, or nothing, means that the request is carried out, as before there were modes.
    init(_ field: JSONValue?) { self = field?.string.flatMap(Self.init(rawValue:)) ?? .carryOut }
}

/// What the server last said about a request in which nothing is done for the person.
public struct Guiding: Sendable, Equatable {
    /// How the server begins a title that says what it waits for.
    static let waiting = "Waiting: "

    private(set) var mode = RequestMode.carryOut
    private var title = ""
    private var isAsking = false
    private var task = ""
    private var rev = 0
    /// What the server told the person to do, until it waits for something else.
    private var told = ""
    /// It was said after the title, so it goes with the next one.
    private var isNews = false

    public init() {}

    /// With another `maximus.task`. An older one changes nothing, and neither does one that only says that the server hears
    /// something, because it names no mode.
    func after(_ message: JSONValue, epoch: Int) -> Guiding {
        guard message["epoch"]?.int == epoch, let state = message["state"]?.string, ["working", "asking"].contains(state),
            let name = message["task"]?.string, let number = message["rev"]?.int, name != task || number >= rev
        else { return self }
        var next = Guiding()
        (next.mode, next.title, next.isAsking) = (RequestMode(message["mode"]), message["title"]?.string ?? "", state == "asking")
        (next.task, next.rev) = (name, number)
        let isSameRequest = name == task && number == rev, isSameTitle = next.title == title
        if isSameRequest, isSameTitle || isNews { (next.told, next.isNews) = (told, isNews && isSameTitle) }
        return next
    }

    /// With another `maximus.say`.
    func told(_ message: JSONValue, epoch: Int) -> Guiding {
        guard message["epoch"]?.int == epoch, message["task"]?.string == task, let text = message["text"]?.string else { return self }
        var next = self
        (next.told, next.isNews) = (text, true)
        return next
    }

    /// What the bar says while the server works. Nothing if the core's own words are to stay.
    /// - Parameter text: the core's words: the title, what the server said last, or something about the core itself.
    func working(_ text: String) -> String? {
        guard !text.isEmpty, !CoreNotice.isOne(text) else { return nil }
        if let yourTurn { return yourTurn }
        // What the server said is worth more than that it only shows or watches.
        guard text == title else { return nil }
        return switch mode {
        case .carryOut: nil
        case .show: "Showing you where…"
        case .help: "Finding your next step…"
        case .watch: watching
        }
    }

    /// What the bar says while the person uses the mouse or the keyboard. Nothing was taken over from Maximus then.
    var meanwhile: String? { yourTurn ?? (mode == .watch && waitsFor != nil ? watching : nil) }

    private var yourTurn: String? {
        guard mode == .help, isAsking || waitsFor != nil else { return nil }
        return "Your turn: \(told.isEmpty ? waitsFor ?? title : told)"
    }
    private var watching: String { waitsFor.map { "Watching for: \($0)" } ?? "Watching for what you asked about…" }
    private var waitsFor: String? {
        guard title.hasPrefix(Self.waiting), title.count > Self.waiting.count else { return nil }
        return String(title.dropFirst(Self.waiting.count))
    }
}
