import Foundation
import MaximusKit
import MaximusLink
@testable import SemaforeClient
import Testing
import os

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

    /// The code counts, whatever status comes with it.
    @Test func eachKindOfRefusalMeansSomethingElse() {
        func said(_ status: Int, _ code: String, _ left: Int? = nil) -> WireEvent {
            let refusal = AdmissionRefusal(status: status, retryAfterSeconds: 9, code: code, readyInSeconds: left)
            return SemaforeWire.outcome(of: AgentError.admissionRefused(refusal), hadToken: true)
        }
        #expect(said(503, "capacity_starting") == .waiting(.starting(minutes: nil), askAgain: 9))
        #expect(said(503, "capacity_starting", 100) == .waiting(.starting(minutes: 2), askAgain: 9))
        for code in ["capacity_busy", "app_busy", "queue_full"] { #expect(said(503, code) == .waiting(.full, askAgain: 9)) }
        #expect(said(429, "session_quota") == .waiting(.full, askAgain: 9))
        #expect(said(503, "overloaded") == .waiting(.busy, askAgain: 9) && said(429, "overloaded") == .waiting(.busy, askAgain: 9))
        for (status, code) in [(503, "app_paused"), (409, "app_suspended"), (503, "start_failed")] {
            #expect(said(status, code) == .waiting(.cannotStart, askAgain: 9))
        }
        // Whatever this is, it is not known to be starting.
        #expect(said(503, "from_the_future") == .waiting(.busy, askAgain: 9))
        #expect(said(403, "from_the_future") == .refused("The token was not accepted."))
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

    // MARK: A made-up platform on this Mac

    /// Lets everybody in at the gateway, and counts the waits that are no failures.
    private final class OpenDoor: ServerEntry {
        let place: ServerPlace
        let waits = OSAllocatedUnfairLock(initialState: 0)
        let obstacle: String? = nil
        init(port: Int) throws { place = try ServerPlace("ws://127.0.0.1:\(port)/agent") }
        convenience init(_ gateway: Gateway) throws { try self.init(port: gateway.port) }
        func rested() {}
        func hadToWait() { waits.withLock { $0 += 1 } }
        func enter() async throws -> Entrance {
            Entrance(access: ServerAccess(place: place, token: nil), cannotStart: { .refused("look at it: \($0 ?? "")") }) { _ in }
        }
        func turnedAway(status: Int) -> WireEvent { .lost("turned away with \(status)") }
    }
    private static let short = SemaforeWire.Patience(whole: .milliseconds(1500), quiet: .milliseconds(300))
    /// For an answer that comes at once, however busy this Mac is.
    private static let long = SemaforeWire.Patience(whole: .seconds(50), quiet: .seconds(40))

    private func hear(_ answer: Gateway.Answer, count: Int, _ patience: SemaforeWire.Patience = long) async throws -> (heard: [WireEvent], waits: Int) {
        let gateway = try await Gateway(answer), door = try OpenDoor(gateway)
        let wire = SemaforeWire(entry: door, patience: patience)
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually { heard.count >= count }
        try await Task.sleep(for: .milliseconds(100))
        return (heard, door.waits.withLock { $0 })
    }

    @Test func thePlatformHasTimeToStart() {
        #expect(SemaforeWire.Patience.platform.whole == .seconds(150), "a copy took 80 to 100 s to start")
        #expect(SemaforeWire.options(.platform).connectTimeout == SemaforeWire.Patience.platform.whole)
        #expect(SemaforeWire.options(.server).connectTimeout == .seconds(10))
    }

    /// No answer, an end without one, or a gateway in between that lost its patience: all the same start.
    @Test(arguments: [Gateway.Answer(isSilent: true), .init(after: 0.8, status: 504), .init(after: 0.8, status: 502), .init(after: 0.8, status: nil)])
    func aCallThatWasHeldIsNoFailure(_ answer: Gateway.Answer) async throws {
        let (heard, waits) = try await hear(answer, count: 2, Self.short)
        #expect(heard == [.starting, .waiting(.held(isLong: true), askAgain: 1)] && waits == 1)
    }

    /// The platform held the caller for more than a minute, which is a usual limit in many places, and then let it in.
    @Test(.enabled(if: RealServer.python != nil, RealServer.missing), arguments: [1.0, 65])
    func aCallThatWasHeldIsLetIn(after seconds: Double) async throws {
        let server = try await RealServer(), relay = try await Relay(to: server.port, after: seconds)
        let door = try OpenDoor(port: relay.port)
        let wire = SemaforeWire(entry: door, patience: .init(whole: SemaforeWire.Patience.platform.whole, quiet: .milliseconds(300)))
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually(within: seconds + 60) { heard.contains { if case .opened = $0 { true } else { false } } }
        #expect(heard.first == .starting && door.waits.withLock { $0 } == 0)
        wire.close()
    }

    @Test func aGatewayThatFailsAtOnceIsAFailure() async throws {
        let (heard, waits) = try await hear(.init(status: 502), count: 1)
        #expect(heard == [.lost("The server is busy or not ready")] && waits == 0)
    }

    @Test func theCodeOfTheRefusalArrives() async throws {
        let headers = ["Retry-After": "5", "X-Semafore-Refusal": "capacity_starting", "X-Semafore-Ready-In": "130"]
        let starting = try await hear(.init(status: 503, headers: headers), count: 1)
        #expect(starting.heard == [.waiting(.starting(minutes: 3), askAgain: 5)] && starting.waits == 1)
        let full = try await hear(.init(status: 503, headers: ["X-Semafore-Refusal": "capacity_busy"]), count: 1)
        #expect(full.heard == [.waiting(.full, askAgain: nil)] && full.waits == 1)
    }

    /// Whoever runs the app themselves hears what to do. No status hides it.
    @Test(arguments: [403, 409, 503]) func aPausedAppIsNotAskedAgain(_ status: Int) async throws {
        let (heard, waits) = try await hear(.init(status: status, headers: ["X-Semafore-Refusal": "app_paused"]), count: 1)
        #expect(heard == [.refused("look at it: app_paused")] && waits == 1)
    }

    /// Stop in the middle of a start: the call ends, and nothing is heard of it any more.
    @Test(arguments: [0.05, 0.6]) func stopEndsACallThatIsHeld(after seconds: Double) async throws {
        let gateway = try await Gateway(.init(isSilent: true))
        let wire = SemaforeWire(entry: try OpenDoor(gateway), patience: .init(whole: .seconds(30), quiet: .milliseconds(300)))
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually { gateway.calls == 1 }
        try await Task.sleep(for: .seconds(seconds))
        let before = heard
        wire.close()
        try await eventually { gateway.open == 0 }
        try await Task.sleep(for: .milliseconds(500))
        #expect(heard == before)
    }

    /// The whole way: the app does not hang up while the server starts, and gives up in the end.
    @Test func aStartIsOneWaitForThePerson() async throws {
        let gateway = try await Gateway(.init(isSilent: true)), door = try OpenDoor(gateway)
        let link = ServerConnection(clock: SystemClock()) { SemaforeWire(entry: door, patience: Self.short) }
        var states: [LinkState] = []
        link.onEvent = { if case .link(let state) = $0 { states.append(state) } }
        link.connect()
        try await eventually { gateway.calls == 3 }
        #expect(states.first == .connecting && states.count > 1 && states.dropFirst().allSatisfy { [.waiting(.held(isLong: false)), .waiting(.held(isLong: true))].contains($0) })
        link.rest()
        try await eventually { gateway.open == 0 }
        try await Task.sleep(for: .seconds(2))
        #expect(gateway.calls == 3)
    }

    /// A server that lets the app in anew each time says itself why it does not.
    @Test(arguments: [WireEvent.lost("busy"), .refused("Sign in.")]) func aClosedDoorSaysWhy(_ event: WireEvent) async throws {
        let wire = SemaforeWire(entry: Door(problem: EntryProblem(event)))
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually { !heard.isEmpty }
        #expect(heard == [event])
    }

    /// A server of the person's own is not held by anybody, so silence is no start.
    @Test func theClientHandsOnThatTheServerIsStarting() async throws {
        let gateway = try await Gateway(.init(status: 503, headers: ["Retry-After": "7"]))
        let wire = SemaforeWire(place: try ServerPlace("ws://127.0.0.1:\(gateway.port)/agent"), token: nil)
        var heard: [WireEvent] = []
        wire.onEvent = { heard.append($0) }
        wire.open(picturesAfter: 0)
        try await eventually { !heard.isEmpty }
        #expect(heard == [.waiting(.starting(minutes: nil), askAgain: 7)])
    }
}
