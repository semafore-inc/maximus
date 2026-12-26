import MaximusKit
import Testing

@testable import MaximusLink

/// What the server says about the lasting memory reaches the core as it is.
@MainActor struct MemoryLinkTests {
    @Test func bothMessagesPass() {
        let line = Line(), message: JSONValue = ["v": 1, "epoch": 1, "id": "k1"]
        line.wire.onEvent?(.message(topic: "maximus.permit", message))
        #expect(line.events.last == .permit(message))
        line.wire.onEvent?(.message(topic: "maximus.keep", message))
        #expect(line.events.last == .keep(message))
        #expect(WireEvent.topics.isSuperset(of: ["maximus.permit", "maximus.keep"]))
    }
}
