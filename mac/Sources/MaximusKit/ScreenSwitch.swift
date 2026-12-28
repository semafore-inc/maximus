import Foundation

/// The one press on the bar that ends the pictures of the screen, or lets them go on.
public enum ScreenSwitch: Sendable, Equatable {
    case pause
    case goOn

    public var words: String { self == .pause ? "Pause" : "Continue" }
    public var icon: String { self == .pause ? "pause.fill" : "play.fill" }
    public var help: String { self == .pause ? "Pause. No picture of the screen is sent until you continue" : "Continue. The screen is sent again" }
    /// For a screen reader, where "Pause" alone could be about the task.
    public var label: String { self == .pause ? "Pause sending the screen" : "Continue to send the screen" }
}

extension Session {
    /// Nothing while no picture leaves and none would without the person.
    public var screenSwitch: ScreenSwitch? { isPaused ? .goOn : canPause ? .pause : nil }
}
