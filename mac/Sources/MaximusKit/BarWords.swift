import Foundation

public enum MicrophoneState: Sendable, Equatable {
    case off
    case on
    /// Resting while a password field has the focus.
    case resting
    case blocked(String)

    public var words: String {
        switch self {
        case .off: "Mic off"
        case .on: "Mic on"
        case .resting: "Mic resting"
        case .blocked: "Mic not allowed"
        }
    }
    public var icon: String { self == .on ? "mic.fill" : "mic.slash" }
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

/// What the bar says in each state. Every state has an icon and words, never colour alone.
public struct BarWords: Sendable, Equatable {
    public let icon: String
    public let state: String
    public let headline: String
    public let buttons: [BarButton]

    public init(
        state: BarState, text: String, transcript: String, microphone: MicrophoneState, approval: Approval?,
        atPassword: Bool = false
    ) {
        let hears = microphone == .on
        switch state {
        case .idle where hears, .listening:
            icon = "waveform"
            self.state = "Listening"
            headline = transcript.isEmpty ? "Go ahead, I'm listening" : transcript
            buttons = [hears ? .mute : .talk] + (state == .idle ? [.settings] : [.stop])
        case .idle:
            icon = "circle"
            self.state = "Ready"
            headline = "Ask or show me..."
            buttons = [.talk, .settings]
        case .working:
            icon = "arrow.triangle.2.circlepath"
            self.state = "Working"
            headline = !transcript.isEmpty ? transcript : text.isEmpty ? "Working" : text
            buttons = [hears ? .mute : .talk, .stop]
        case .review:
            icon = "exclamationmark.circle"
            self.state = "Needs you"
            headline = approval?.summary ?? (text.isEmpty ? "Your yes is needed" : text)
            buttons = [.review, .stop]
        case .paused:
            icon = "pause.circle"
            self.state = "Paused"
            headline = atPassword ? "Password field. This part is yours" : text.isEmpty ? "You took over" : text
            buttons = [.resume, .stop]
        case .offline:
            icon = "wifi.slash"
            self.state = "Offline"
            headline = text.isEmpty ? "Connection lost. Nothing is running" : text
            buttons = [.retry]
        case .failed:
            icon = "exclamationmark.triangle"
            self.state = "Stopped"
            headline = text.isEmpty ? "Maximus must be restarted" : text
            buttons = [.restart]
        }
    }
}

public enum Looking: Sendable, Equatable {
    case no
    case yes(destination: String)
    case resting

    public var words: String {
        switch self {
        case .no: "Not looking"
        case .yes(let destination): "Screen → \(destination)"
        case .resting: "Not looking at a password"
        }
    }
    public var icon: String { if case .yes = self { "eye.fill" } else { "eye.slash" } }
}
