import MaximusKit
import Testing

@testable import MaximusLink

/// What the server says about the lasting memory reaches the core as it is.
@MainActor struct MemoryLinkTests {
    @Test func itPasses() {
        let line = Line(), message: JSONValue = ["v": 1, "epoch": 1, "id": "k1"]
        line.wire.onEvent?(.message(topic: "maximus.keep", message))
        #expect(line.events.last == .keep(message))
        #expect(WireEvent.topics.contains("maximus.keep"))
    }
}
