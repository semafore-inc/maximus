import Foundation

public enum MicrophoneState: Sendable, Equatable {
    case off
    case on
    /// Resting while a password field has the focus, and while the screen is locked or asleep. Comes back by itself.
    case resting
    /// The person wants it on, but nobody would hear it now. It comes back with the connection.
    case waiting
    case blocked(String)

    public var words: String {
        switch self {
        case .off: "Mic off"
        case .on: "Mic on"
        case .resting: "Mic resting"
        case .waiting: "Mic on, waiting for the connection"
        case .blocked: "Mic not allowed"
        }
    }
    public var icon: String { self == .on ? "mic.fill" : self == .waiting ? "mic" : "mic.slash" }
}

public enum BarButton: Sendable, Equatable, CaseIterable {
    case talk, mute, settings, review, resume, retry, restart, stop

    public var words: String {
        switch self {
        case .talk: "Talk"
        case .mute: "Mute"
        case .settings: "Settings"
        case .review: "Review"
        case .resume: "Resume"
        case .retry: "Retry"
        case .restart: "Restart"
        case .stop: "Stop"
        }
    }
    public var icon: String {
        switch self {
        case .talk: "mic"
        case .mute: "mic.slash"
        case .settings: "gearshape"
        case .review: "hand.raised"
        case .resume: "play.fill"
        case .retry: "arrow.clockwise"
        case .restart: "arrow.counterclockwise"
        case .stop: "stop.fill"
        }
    }
}

/// What the core puts on the bar in place of an answer, word for word. It has no separate effect for either, and an answer
/// that says the same is only shown in another place.
enum CoreNotice {
    static let all: Set<String> = [
        "Restart Maximus to carry on", "That did not get through. Please ask again", "Maximus cannot reach its server",
        "Maximus cannot reach its server. Please ask again",
    ]
    static func isOne(_ text: String) -> Bool { all.contains(text) }
}

/// What the bar says in each state: one message, and an icon with a word for the state, never colour alone.
public struct BarWords: Sendable, Equatable {
    public let icon: String
    public let state: String
    /// The one thing that the bar says now.
    public let headline: String
    /// The headline only asks the person to say or write something.
    public let isInvitation: Bool
    /// The headline says that Maximus only shows, helps or watches.
    public let isGuiding: Bool
    public let buttons: [BarButton]
    /// More than this is never laid out, in Unicode scalars. A long text takes long.
    static let longestHeadline = 300
    /// What the bar's two lines can show of an answer, in Unicode scalars. A longer one has a row of its own below.
    static let longestAnswer = 64
    static let invitation = "Ask Maximus…"

    private static func cut(_ text: String) -> String { String(String.UnicodeScalarView(text.unicodeScalars.prefix(longestHeadline))) }

    /// Whether the bar itself can show this answer whole.
    public static func fits(_ answer: String) -> Bool {
        answer.unicodeScalars.count <= longestAnswer && !answer.contains(where: \.isNewline)
    }

    /// - Parameters:
    ///   - isUnheard: the microphone is wanted, but nobody would hear it. It can still be turned off.
    ///   - reply: what the server said about the last request, until the next one begins.
    ///   - trail: the steps of a request that was not finished, for what the server did not say.
    ///   - guiding: whether the server carries the request out, or only shows, helps or watches.
    public init(
        state: BarState, text: String, transcript: String, microphone: MicrophoneState, isUnheard: Bool = false, approval: Approval?,
        atPassword: Bool = false, link: LinkState = .none, hasAsked: Bool = false, isUnfinished: Bool = false, reply: String = "",
        trail: Trail = Trail(), guiding: Guiding = Guiding()
    ) {
        // For the person this is no different from a connection where nothing is running.
        let state = state == .offline && (link == .resting || link == .moving) ? .idle : state
        let text = link == .resting || link == .moving ? "" : Self.cut(text)
        let hears = microphone == .on, voice: BarButton = hears || isUnheard ? .mute : .talk
        var invites = false
        var guidance: String?
        switch state {
        case .idle, .listening:
            // What the core says about itself is newer than any answer.
            let isStuck = isUnfinished && text.isEmpty
            let said = isStuck ? NotFinished(asked: "", reply: reply, after: trail, canSend: false).message : reply
            let result = Self.fits(said) ? said : isStuck ? "Not finished. What happened is below" : "The answer is below"
            (icon, self.state) = hears || state == .listening ? ("waveform", "Listening") : isStuck ? ("exclamationmark.bubble", "Not finished") : ("circle", "Ready")
            invites = transcript.isEmpty && text.isEmpty && said.isEmpty
            headline = !transcript.isEmpty ? transcript : !text.isEmpty ? text : said.isEmpty ? Self.invitation : result
            buttons = [voice] + (state == .idle ? [.settings] : [.stop])
        case .working:
            icon = "arrow.triangle.2.circlepath"
            self.state = "Working"
            guidance = transcript.isEmpty ? guiding.working(text) : nil
            headline = !transcript.isEmpty ? transcript : guidance.map(Self.cut) ?? (text.isEmpty ? "Working" : text)
            buttons = [voice, .stop]
        case .review:
            icon = "exclamationmark.circle"
            self.state = "Needs you"
            headline = approval?.summary ?? (text.isEmpty ? "Your yes is needed" : text)
            buttons = [.review, .stop]
        case .paused:
            icon = "pause.circle"
            self.state = "Paused"
            // The core only says that the person took over.
            guidance = atPassword ? nil : guiding.meanwhile
            headline = atPassword ? "Password field. This part is yours" : guidance.map(Self.cut) ?? "You're in control"
            buttons = [.resume, .stop]
        case .offline:
            let lost = text.isEmpty ? "Connection lost. Nothing is running" : text
            switch link {
            // For a moment after the server answered, until the core has heard of it.
            case .none, .connected, .resting, .moving: (icon, self.state, headline, buttons) = ("wifi.slash", "Offline", lost, [.retry])
            case .connecting:
                (icon, self.state, headline, buttons) = ("wifi", "Connecting", hears ? "One moment. Speak when it says Listening" : "Connecting to your server", hasAsked ? [.stop, .settings] : [.settings])
            case .tryingAgain:
                // What happened, and that Maximus is putting it right.
                (icon, self.state, headline, buttons) = ("arrow.clockwise", "Trying again", link.words, [.retry, .settings])
            case .waiting(let wait):
                (icon, self.state, headline, buttons) = ("hourglass", wait.state, wait.words, [wait.isForAll ? .stop : voice, .settings])
            case .refused(let why):
                (icon, self.state, headline, buttons) = ("wifi.slash", "Not connected", why, [.retry, .settings])
            }
        case .failed:
            icon = "exclamationmark.triangle"
            self.state = "Stopped"
            headline = text.isEmpty ? "Maximus must be restarted" : text
            buttons = [.restart]
        }
        (isInvitation, isGuiding) = (invites, guidance != nil)
    }
}

public enum Looking: Sendable, Equatable {
    case no
    case yes(destination: String)
    /// In the core's words, which name the place and for how long.
    case sending(String)
    /// The person paused it, or the live view that they chose does not run. Says why.
    case off(String)
    case resting

    public var words: String {
        switch self {
        case .no: "Not looking"
        case .yes(let destination): "Screen → \(destination)"
        case .sending(let words), .off(let words): words
        case .resting: "Not looking at a password"
        }
    }
    /// For the menu bar, where there is no room for whole sentences.
    public var short: String {
        switch self {
        case .sending: "sending the screen"
        case .off: "not looking"
        case .no, .yes, .resting: words
        }
    }
    public var icon: String { isOn ? "eye.fill" : "eye.slash" }
    /// Too long for the line with the state.
    public var isSentence: Bool {
        switch self {
        case .sending, .off: true
        case .no, .yes, .resting: false
        }
    }
    public var isOn: Bool {
        switch self {
        case .yes, .sending: true
        case .no, .off, .resting: false
        }
    }
}
