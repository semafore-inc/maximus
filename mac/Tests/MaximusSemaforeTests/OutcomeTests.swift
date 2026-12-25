import Foundation
import MaximusLink
import Network
@testable import SemaforeClient
import Testing

@testable import MaximusSemafore

/// What an ended connection means for the person. Needs no server.
@MainActor struct OutcomeTests {
    private func refusal(_ status: Int, hadToken: Bool = true) -> WireEvent {
        SemaforeWire.outcome(of: AgentError.admissionRefused(AdmissionRefusal(status: status, retryAfterSeconds: nil)), hadToken: hadToken)
    }
    private func triesAgain(_ event: WireEvent) -> Bool { if case .lost = event { true } else { false } }

    @Test func onlyWhatThePersonHasToChangeStopsTheRetries() {
        for status in [404, 408, 429, 500, 502, 504] { #expect(triesAgain(refusal(status)), "\(status)") }
        for status in [301, 302, 401, 403] { #expect(!triesAgain(refusal(status)), "\(status)") }
        #expect(refusal(401) == .refused("The token was not accepted."))
        #expect(refusal(401, hadToken: false) != refusal(401))
        #expect(triesAgain(SemaforeWire.outcome(of: AgentError.timedOut, hadToken: false)))
    }

    @Test func everyEndOfAConnectionIsFollowedByAnother() {
        #expect(triesAgain(SemaforeWire.outcome(of: .requested)) && triesAgain(SemaforeWire.outcome(of: .endedByServer(code: 1001, reason: ""))))
        // The client library ended these, so what the server did not get is sent again.
        guard case .ended = SemaforeWire.outcome(of: .receiveOverflow) else { return #expect(Bool(false)) }
    }

    @Test func aServerThatIsStartingIsNoFailure() {
        let refusal = AdmissionRefusal(status: 503, retryAfterSeconds: 20)
        #expect(SemaforeWire.outcome(of: AgentError.admissionRefused(refusal), hadToken: false) == .waiting(.starting(minutes: nil), askAgain: 20))
        #expect(self.refusal(503) == .waiting(.starting(minutes: nil), askAgain: nil))
    }

    /// The words are the client library's own, as it says them for the person.
    @Test func aPlannedEndIsKnown() {
        func lost(_ code: Int, _ reason: String) -> WireEvent { SemaforeWire.outcome(of: .connectionLost(TransportError.closed(code: code, reason: reason).words)) }
        #expect(lost(1001, "server_stopping") == .moved)
        #expect(SemaforeWire.outcome(of: .endedByServer(code: 1008, reason: "max_duration")) == .moved)
        #expect(lost(1013, "making_room") == .waiting(.madeRoom, askAgain: nil))
        #expect(triesAgain(lost(1013, "busy")) && triesAgain(lost(1001, "")) && triesAgain(SemaforeWire.outcome(of: .endedByServer(code: 1008, reason: "other"))))
    }

    private struct Door: ServerEntry {
        let problem: EntryProblem
        let obstacle: String? = nil
        func rested() {}
        func hadToWait() {}
        func enter() async throws -> Entrance { throw problem }
        func turnedAway(status: Int) -> WireEvent { .lost("turned away with \(status)") }
    }

    /// A server that lets the app in anew each time says itself why it does not.
    @Test(arguments: [WireEvent.lost("busy"), .refused("Sign in.")]) func aClosedDoorSaysWhy(_ event: WireEvent) async throws {
        let wire = SemaforeWire(entry: Door(problem: EntryProblem(event)))
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually(within: 5) { !heard.isEmpty }
        #expect(heard == [event])
    }

    /// The real client library, and something on this Mac that answers like a server that is starting.
    @Test func theClientHandsOnThatTheServerIsStarting() async throws {
        let listener = try NWListener(using: .tcp, on: .any)
        defer { listener.cancel() }
        listener.newConnectionHandler = { line in
            line.start(queue: .global())
            line.receive(minimumIncompleteLength: 1, maximumLength: 65_536) { _, _, _, _ in
                let body = #"{"ok": false, "data": {"ask_again_s": 7, "ready_in_s": 480}, "error": "starting"}"#
                let head = "HTTP/1.1 503 Service Unavailable\r\nRetry-After: 7\r\nContent-Type: application/json\r\nContent-Length: \(body.utf8.count)\r\nConnection: close\r\n\r\n"
                line.send(content: Data((head + body).utf8), completion: .contentProcessed { _ in line.cancel() })
            }
        }
        listener.start(queue: .global())
        try await eventually(within: 5) { (listener.port?.rawValue ?? 0) > 0 }
        let port = try #require(listener.port?.rawValue)
        let wire = SemaforeWire(place: try ServerPlace("ws://127.0.0.1:\(port)/agent"), token: nil)
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually(within: 10) { !heard.isEmpty }
        #expect(heard == [.waiting(.starting(minutes: nil), askAgain: 7)])
    }
}
