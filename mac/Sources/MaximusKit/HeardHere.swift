/// What this Mac turns into text itself when the person speaks. Setup and Settings say what follows from it for them.
///
/// This is about what the app does, not about what it could do: the recogniser can be there, and hear only the answer to a
/// question, while every request still leaves as sound.
public enum HeardHere: Sendable, Equatable, CaseIterable {
    /// Only a yes or no to a question. The server gets everything else as sound.
    case answers
    /// All of it. No request leaves as sound, also not before the download is there.
    case everything

    /// The name of the download in setup and Settings.
    public var name: String { self == .answers ? "Yes and no by voice" : "Speech on this Mac" }

    // MARK: What is sent

    public var sentTitle: String { self == .answers ? "What you say" : "What you say, as text" }
    public var sentText: String {
        (self == .answers ? "" : "Your Mac turns it into text itself. ")
            + "While the bar says “Mic on”. It is on from the start, and one press on the bar turns it off."
    }
    /// For the list of what is never sent.
    public var staysHere: String? { self == .answers ? nil : "It stays on your Mac. Only the text of what you say is sent." }

    /// All that goes to a server, inside a sentence.
    public var everythingSent: String { self == .answers ? "your screen, voice and requests" : "your screen and your requests, spoken ones as text," }
    /// The same at the beginning of one.
    public var everythingSentFirst: String { "Y" + everythingSent.dropFirst() }
}
