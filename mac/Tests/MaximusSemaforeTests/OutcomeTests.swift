import MaximusLink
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
        for status in [404, 408, 429, 500, 502, 503, 504] { #expect(triesAgain(refusal(status)), "\(status)") }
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
}
