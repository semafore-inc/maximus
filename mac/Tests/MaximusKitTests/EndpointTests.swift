import Testing

@testable import MaximusKit

/// When a sentence is over is read from its shape, not from a fixed half second.
struct EndpointTests {
    @Test(arguments: [
        "Open the settings.", "Is this right?", "Make it blue!", "No wait.", "page down", "Go back.", "go back", "stop", "Scroll up.",
        "Turn it on.",
    ])
    func aWholeSentenceEndsSooner(words: String) {
        #expect(Endpoint.shape(of: words) == .closed)
        #expect(Endpoint.pauseMs(after: words) < Endpoint.usualMs)
    }

    @Test(arguments: [
        "open the settings and", "open the settings then", "move this to", "Move this to the", "make it blue but", "send it to Anna,",
        "set the timer to twenty", "about three hundred", "two point", "open the…", "open the settings and then...", "do not", "Don't",
        "make it —",
    ])
    func anUnfinishedSentenceWaitsLonger(words: String) {
        #expect(Endpoint.shape(of: words) == .open)
        #expect(Endpoint.pauseMs(after: words) > Endpoint.usualMs)
    }

    @Test(arguments: [
        "", "open the settings", "scroll down", "make this a bar chart", "yes", "Yes.", "go to page 2.", "page five", "Scroll down one.",
        "What is this for?", "Open the settings and.", "turn it on", "scroll up", "um", "open the um",
    ])
    func everythingElseWaitsAsBefore(words: String) {
        #expect(Endpoint.shape(of: words) == .usual)
        #expect(Endpoint.pauseMs(after: words) == 500)
    }
}
