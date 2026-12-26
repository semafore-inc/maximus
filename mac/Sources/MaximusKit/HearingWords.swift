import Observation

/// What setup and Settings say about the download that speech needs. Nothing for a Mac that cannot use it.
public struct HearingWords: Sendable, Equatable {
    public enum Kind: Sendable, Equatable { case plain, good, care }
    public enum Press: Sendable, Equatable { case load, pause }
    public struct Button: Sendable, Equatable {
        public let title: String
        public let press: Press
        public init(_ title: String, _ press: Press) { (self.title, self.press) = (title, press) }
    }

    public let kind: Kind
    /// One line, or a few sentences while there is something to decide.
    public let text: String
    /// Where it comes from, before the first press. While it loads, what happens if the app quits.
    public var more: String?
    public var button: Button?
    /// How much is there, from 0 to 1. Only while it loads.
    public var fraction: Double?
    /// Whether there is something that the person can put off.
    public var canWait = false
    /// For a list, in two or three words.
    public let brief: String
    /// For VoiceOver when it changes. Without numbers, which change all the time.
    public var spoken: String { fraction == nil ? text : "Downloading what speech needs" }

    public init?(_ state: HearingFilesState, _ here: HeardHere) {
        switch state {
        case .impossible: return nil
        case .missing(let left, let all) where left < all:
            (kind, brief) = (.plain, "Not finished")
            text = "The download for speech is not finished. \(Self.up(left)) of \(Self.up(all)) are left." + Self.until(here)
            (button, canWait) = (Button("Go on", .load), true)
        case .missing(_, let all):
            (kind, brief) = (.plain, "Not downloaded")
            text = Self.offer(Self.up(all), here) + Self.until(here)
            more = "It comes from huggingface.co (Nemotron by NVIDIA, NVIDIA Open Model License) and github.com (NeMo-Speech.cpp, Apache 2.0)."
            (button, canWait) = (Button("Download \(Self.up(all))", .load), true)
        case .loading(let done, let all):
            (kind, brief) = (.plain, "Downloading")
            text = "Downloading: \(Self.down(done)) of \(Self.up(all))"
            fraction = all > 0 ? min(1, max(0, Double(done) / Double(all))) : 0
            more = "If you quit Maximus, it goes on at the next start."
            button = Button("Pause", .pause)
        case .checking: (kind, brief, text) = (.plain, "Almost ready", "Checking the download. This takes a few seconds.")
        case .ready: (kind, brief, text) = (.good, "Ready", Self.ready(here))
        case .failed(let problem, let left):
            (kind, brief, text) = (.care, "Not finished", Self.words(for: problem, left: left))
            (button, canWait) = (Button("Try again", .load), true)
        }
    }

    private static func offer(_ size: String, _ here: HeardHere) -> String {
        switch here {
        case .answers: "When Maximus asks you something, you can also just say “yes” or “no”. That needs a download of \(size), once. Your Mac then recognises these answers itself, in English only. Everything else you say still goes to the server."
        case .everything: "To understand you, Maximus needs a download of \(size), once. Your Mac then turns your speech into text itself. English only."
        }
    }
    private static func until(_ here: HeardHere) -> String {
        here == .answers ? " Without it, you answer with the buttons." : " Until then, you can type."
    }
    private static func ready(_ here: HeardHere) -> String {
        switch here {
        case .answers: "When Maximus asks you something, you can now say “yes” or “no”. Your Mac recognises these answers itself, in English only. Everything else you say still goes to the server."
        case .everything: "Your Mac now turns your speech into text itself. English only."
        }
    }

    private static func words(for problem: HearingFilesProblem, left: Int64) -> String {
        switch problem {
        case .offline: "The download stopped, because there is no connection to the internet. \(up(left)) are left."
        case .noSpace(let needed): "There is not enough space on your Mac. The download needs \(up(needed)) of free space."
        case .damaged: "The files for speech are not what their makers published, so Maximus does not use them. \(up(left)) have to be downloaded again."
        case .other: "The download stopped, and Maximus does not know why. \(up(left)) are left."
        }
    }

    /// What is still to come is rounded up, and what is there is rounded down.
    private static func up(_ bytes: Int64) -> String { size(megabytes: Int((Double(max(0, bytes)) / 1_000_000).rounded(.up))) }
    private static func down(_ bytes: Int64) -> String { size(megabytes: Int(max(0, bytes) / 1_000_000)) }

    private static func size(megabytes: Int) -> String {
        guard megabytes >= 1000 else { return "\(megabytes) MB" }
        let tenths = (megabytes + 99) / 100
        return tenths % 10 == 0 ? "\(tenths / 10) GB" : "\(tenths / 10).\(tenths % 10) GB"
    }
}

extension HearingFilesLoading {
    /// Only for a button that the person pressed.
    public func press(_ press: HearingWords.Press) {
        switch press {
        case .load: load()
        case .pause: pause()
        }
    }
}

/// For tests and pictures. Loads nothing.
@MainActor @Observable public final class FakeHearingFiles: HearingFilesLoading {
    public var state: HearingFilesState
    public private(set) var calls: [String] = []
    public init(_ state: HearingFilesState) { self.state = state }
    public func load() { calls.append("load") }
    public func pause() { calls.append("pause") }
}
