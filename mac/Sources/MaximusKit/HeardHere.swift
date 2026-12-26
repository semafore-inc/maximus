/// Who turns what the person says into text. Setup and Settings say what follows from it for them.
///
/// This Mac decides it and no server does: once the recogniser is there, no sound leaves any more.
public enum HeardHere: Sendable, Equatable, CaseIterable {
    /// The recogniser is there. Only text leaves this Mac.
    case everything
    /// It can be downloaded. Until then the server gets the sound, if it can hear.
    case later
    /// It was there, and cannot be used now. The person was told that the sound never leaves this Mac, so nobody hears them until it is
    /// back, or until they choose to send the sound.
    case notNow
    /// This Mac cannot do it, so that stays as it is.
    case never

    /// - Parameters:
    ///   - state: nothing if this build cannot load what speech needs.
    ///   - staysHere: `AppSettings.soundStaysHere`.
    public init(_ state: HearingFilesState?, staysHere: Bool = false) {
        self =
            switch state {
            case .ready: .everything
            case _ where staysHere: .notNow
            case nil, .impossible: .never
            case .missing, .loading, .checking, .failed: .later
            }
    }

    /// Whatever happens, no sound goes to a server.
    public var keepsSound: Bool { self == .everything || self == .notNow }

    /// The name of the download in setup and Settings.
    public static let name = "Speech on this Mac"

    // MARK: What is sent

    public var sentTitle: String { keepsSound ? "What you say, as text" : "What you say, as sound" }
    public var sentText: String {
        let isOn = "While the bar says “Mic on”. It is on from the start, and one press on the bar turns it off."
        return switch self {
        case .everything: "Your Mac turns it into text itself. " + isOn
        case .notNow: "Your Mac cannot turn it into text right now, so the microphone stays off. Once it can, only the text is sent. " + isOn
        case .later: isOn + " Once your Mac has the download for speech, only the text is sent."
        case .never: isOn
        }
    }
    /// For the list of what is never sent.
    public var staysHere: String? { keepsSound ? "It stays on your Mac. Only the text of what you say is sent." : nil }

    /// All that goes to a server, inside a sentence.
    public var everythingSent: String { keepsSound ? "your screen and your requests, spoken ones as text," : "your screen, voice and requests" }
    /// The same at the beginning of one.
    public var everythingSentFirst: String { "Y" + everythingSent.dropFirst() }

    /// For Settings: which of the two ways is in use now.
    public var inUse: String {
        switch self {
        case .everything: "Leaves your Mac as text only"
        case .notNow: "Does not leave your Mac"
        case .later, .never: "Leaves your Mac as sound"
        }
    }
    public var inUseText: String {
        switch self {
        case .everything: "Your Mac turns your voice into text itself, in English only. The sound never leaves it."
        case .notNow: "Your Mac cannot turn your voice into text right now, so the microphone is off. You can type. The sound goes to your server only if you choose that here."
        case .later: "The sound of your voice goes to your server, if that can hear. With the download for speech, only text would leave your Mac."
        case .never: "The sound of your voice goes to your server, if that can hear. This Mac cannot turn it into text itself."
        }
    }

    // MARK: Nobody hears

    /// For Settings: the button that sends the sound after all. Only where it would change something.
    public var sendsSoundInstead: String? { self == .notNow ? "Send the sound to my server instead" : nil }

    /// The recogniser of the server failed, and it can come back at any time.
    public static let stoppedHearing = "Your server cannot hear you right now, so please type. The microphone comes back by itself."
    /// For VoiceOver. Everybody else sees that the microphone is on.
    public static let hearsAgain = "Maximus can hear you again."

    /// What the bar says if nobody takes what the person says.
    public var cannotHear: String {
        switch self {
        case .everything: "This server does not take spoken requests yet, so please type. The microphone comes on by itself with one that does."
        case .notNow: "Speech on this Mac is not ready, so please type."
        case .later: "This server cannot hear you, so please type. To speak, get the download for speech in Settings."
        case .never: "This server cannot hear you, so please type. To speak with it, you need a newer Mac."
        }
    }
}
