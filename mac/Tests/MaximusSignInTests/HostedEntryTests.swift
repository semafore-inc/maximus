import Foundation
import MaximusLink
import Testing
import os

@testable import MaximusSignIn

struct HostedEntryTests {
    private let service = FakeService.working()
    private let time = FakeTime()
    private let keys = MemoryKeys(hasKey: true)
    private let heard = OSAllocatedUnfairLock(initialState: [ServiceProblem]())

    private func entry() -> HostedEntry {
        HostedEntry(client: ServiceClient(service: hosted, carrier: service), keys: keys, waiting: time.waiting) { [heard] problem in
            heard.withLock { $0.append(problem) }
        }
    }
    private static let name = "session-0123456789"

    @Test func givesEachConnectionItsOwnGrant() async throws {
        service.answer("POST /v1/connect", FakeService.grant("sg_one"), FakeService.grant("sg_two"))
        let entry = entry()
        let one = try await entry.enter(), two = try await entry.enter()
        #expect(one.access.token?.reveal() == "sg_one")
        #expect(two.access.token?.reveal() == "sg_two")
        #expect(one.access.place.url.absoluteString == "wss://gateway.example.com/agent")
        #expect(!"\(one)".contains("sg_one"))
        var shown = ""
        dump(one, to: &shown)
        #expect(!shown.contains("sg_one"))
        let names = service.asked.compactMap { $0.claims["jti"] as? String }
        #expect(Set(names).count == 2)
        #expect(service.asked.allSatisfy { $0.claims["act"] as? String == $0.act })
    }

    @Test func aSessionThatEndsAfterAnHourGoesOnAtOnce() async throws {
        let entry = entry()
        for _ in 0..<30 {
            await (try await entry.enter()).opened(Self.name)
            time.pass(.seconds(3600))
        }
        #expect(time.slept.isEmpty)
        #expect(service.count("POST /v1/connect") == 30)
    }

    /// Nobody may ask again and again, whatever goes wrong.
    @Test(arguments: [FakeService.Answer.no(503, "try_again"), .no(429, "too_fast"), .nothing, .raw(502, "<html>"), .raw(200, "hello"), .ok("{}")])
    func waitsLongerAfterEachFailure(_ answer: FakeService.Answer) async throws {
        service.answer("POST /v1/connect", answer)
        let entry = entry()
        for _ in 0..<12 { await #expect(throws: EntryProblem.self) { _ = try await entry.enter() } }
        #expect(time.slept.suffix(6).allSatisfy { $0 == .seconds(60) })
        #expect(zip(time.slept, time.slept.dropFirst()).allSatisfy { $0 <= $1 })
        #expect(time.slept.count == 11)
    }

    @Test func aGrantThatLedNowhereCountsAsAFailure() async throws {
        let entry = entry()
        for _ in 0..<8 { _ = try await entry.enter() }
        #expect(time.slept == [1, 3, 8, 20, 40, 60, 60].map { .seconds($0) })
        // One good session, and the past is forgotten.
        await (try await entry.enter()).opened(Self.name)
        time.pass(.seconds(200))
        let before = time.slept.count
        _ = try await entry.enter()
        #expect(time.slept.count == before)
    }

    @Test func aSessionThatIsOverAtOnceCountsAsAFailure() async throws {
        let entry = entry()
        for _ in 0..<8 {
            await (try await entry.enter()).opened(Self.name)
            time.pass(.milliseconds(200))
        }
        #expect(time.slept.last.map { $0 > .seconds(55) } == true)
    }

    /// Such as when another Mac of the same person takes the only session each time. Every grant costs a part of the day.
    @Test(arguments: [0, 40, 90]) func stopsAfterManyGrantsThatLedNowhere(_ seconds: Int) async throws {
        let entry = entry()
        for _ in 0..<10 {
            await (try await entry.enter()).opened(Self.name)
            time.pass(.seconds(seconds))
        }
        await #expect(throws: EntryProblem(.refused(ServiceProblem.neverStays.words))) { _ = try await entry.enter() }
        #expect(service.count("POST /v1/connect") == 10)
        // The person may press "Try again", and it is still not faster than before.
        time.pass(.zero)
        _ = try await entry.enter()
        #expect(service.count("POST /v1/connect") == 11)
    }

    // MARK: A server that is starting

    private func answer(_ error: String, _ data: String = "null") -> FakeService.Answer { .raw(503, #"{"ok":false,"data":\#(data),"error":"\#(error)"}"#) }

    /// Neither the ten attempts nor the waits that grow are for this, and nobody blames another Mac.
    @Test func aStartIsNoFailure() async throws {
        service.answer("POST /v1/connect", answer("starting", #"{"ask_again_s":10,"ready_in_s":480}"#))
        let entry = entry()
        for _ in 0..<300 {
            await #expect(throws: EntryProblem(.waiting(.starting(minutes: 8), askAgain: 10))) { _ = try await entry.enter() }
            time.pass(.seconds(10))
        }
        service.answer("POST /v1/connect", FakeService.grant())
        _ = try await entry.enter()
        #expect(time.slept.isEmpty)
        #expect(heard.withLock { $0 }.isEmpty)
    }

    /// The server itself can still be starting when the service gave a grant already.
    @Test func aGrantThatMetAStartIsNotCounted() async throws {
        let entry = entry()
        for _ in 0..<50 {
            _ = try await entry.enter()
            entry.hadToWait()
        }
        #expect(time.slept.isEmpty)
        // What went wrong before still counts afterwards.
        for _ in 0..<3 { _ = try await entry.enter() }
        #expect(time.slept == [.seconds(1), .seconds(3)])
    }

    @Test func eachAnswerIsUnderstood() async {
        let cases: [(FakeService.Answer, WireEvent)] = [
            (answer("starting", #"{"ask_again_s":15,"ready_in_s":null}"#), .waiting(.starting(minutes: nil), askAgain: 15)),
            (answer("starting", #"{"ask_again_s":15,"ready_in_s":1}"#), .waiting(.starting(minutes: 1), askAgain: 15)),
            (answer("starting", #"{"ready_in_s":-5}"#), .waiting(.starting(minutes: nil), askAgain: 30)),
            (answer("starting", #"{"ask_again_s":"soon","ready_in_s":"soon"}"#), .waiting(.starting(minutes: nil), askAgain: 30)),
            (answer("starting"), .waiting(.starting(minutes: nil), askAgain: 30)),
            (answer("full", #"{"ask_again_s":20,"ready_in_s":null}"#), .waiting(.full, askAgain: 20)),
            (answer("cannot_start", #"{"ask_again_s":5,"ready_in_s":null}"#), .waiting(.cannotStart, askAgain: 5)),
            (.raw(503, "<html>"), .waiting(.starting(minutes: nil), askAgain: 30)),
            (.raw(503, ""), .waiting(.starting(minutes: nil), askAgain: 30)),
            (answer("something_new", #"{"ask_again_s":5}"#), ServiceProblem.tryAgain.event),
        ]
        service.retryAfter = 30
        for (answer, event) in cases {
            service.answer("POST /v1/connect", answer)
            await #expect(throws: EntryProblem(event)) { _ = try await entry().enter() }
        }
    }

    /// Between tasks the app ends the session itself, and many tasks take less than a minute.
    @Test func manyShortTasksAreNoFailures() async throws {
        let entry = entry()
        for _ in 0..<30 {
            await (try await entry.enter()).opened(Self.name)
            time.pass(.seconds(70))
            entry.rested()
        }
        #expect(time.slept.isEmpty)
        #expect(service.count("POST /v1/connect") == 30)
    }

    /// Such as after a connection that never opened.
    @Test func aRestAfterNothingDoesNotShortenTheWaits() async throws {
        let entry = entry()
        for _ in 0..<4 {
            _ = try await entry.enter()
            entry.rested()
        }
        #expect(time.slept == [1, 3, 8].map { .seconds($0) })
    }

    /// The service does not know that session any more, because the app has just ended it.
    @Test func aNameThatComesTooLateForARestIsNoProblem() async throws {
        service.answer("POST /v1/sessions", .no(404, "no_such_session"))
        let gate = service.hold("POST /v1/sessions")
        let entry = entry()
        let entrance = try await entry.enter()
        let naming = Task { await entrance.opened(Self.name) }
        while service.count("POST /v1/sessions") == 0 { await Task.yield() }
        entry.rested()
        gate.open()
        await naming.value
        _ = try await entry.enter()
    }

    @Test func aMissingKeyIsKnownWithoutAskingAnybody() throws {
        let entry = entry()
        #expect(entry.obstacle == nil)
        try keys.remove()
        #expect(entry.obstacle == ServiceProblem.signInAgain.words)
        #expect(service.asked.isEmpty)
    }

    /// No grant, no cost. So Maximus is back by itself after a night without the internet.
    @Test func aServiceThatIsAwayForLongIsAskedAgain() async throws {
        service.answer("POST /v1/connect", .nothing)
        let entry = entry()
        for _ in 0..<40 { await #expect(throws: EntryProblem(ServiceProblem.noAnswer.event)) { _ = try await entry.enter() } }
        service.answer("POST /v1/connect", FakeService.grant())
        _ = try await entry.enter()
    }

    @Test func aWaitThatNobodyWantsAnyMoreAsksNothing() async throws {
        let entry = entry()
        _ = try await entry.enter()
        let work = Task { () async throws -> Void in
            withUnsafeCurrentTask { $0?.cancel() }
            _ = try await entry.enter()
        }
        await #expect(throws: CancellationError.self) { try await work.value }
        #expect(service.count("POST /v1/connect") == 1)
        // And it takes nothing off the wait of the next one.
        _ = try await entry.enter()
        #expect(time.slept == [.seconds(1)])
    }

    @Test(arguments: [
        (401, "sign_in_again", ServiceProblem.signInAgain), (403, "not_invited", .notInvited), (403, "blocked", .blocked),
        (429, "daily_limit", .dailyLimit), (401, "wrong_time", .wrongTime), (401, "bad_proof", .mistake("bad_proof")),
        (401, "used_before", .mistake("used_before")), (400, "bad_request", .mistake("bad_request")), (418, "<b>", .mistake("unknown answer")),
    ]) func stopsAndSaysWhy(_ status: Int, _ code: String, _ problem: ServiceProblem) async {
        service.answer("POST /v1/connect", .no(status, code))
        let entry = entry()
        await #expect(throws: EntryProblem(.refused(problem.words))) { _ = try await entry.enter() }
        #expect(heard.withLock { $0 } == [problem])
    }

    @Test(arguments: [(503, "try_again", ServiceProblem.tryAgain), (429, "too_fast", .tooFast), (500, "new_code", .tryAgain), (429, "new_code", .tooFast)])
    func triesAgainByItself(_ status: Int, _ code: String, _ problem: ServiceProblem) async throws {
        service.answer("POST /v1/connect", .no(status, code))
        let entry = entry()
        await #expect(throws: EntryProblem(problem.event)) { _ = try await entry.enter() }
        if case .lost = problem.event {} else { Issue.record("it does not try again") }
        await #expect(throws: EntryProblem.self) { _ = try await entry.enter() }
        #expect(time.slept == [problem == .tooFast ? .seconds(20) : .seconds(1)])
    }

    @Test func withoutAKeyNobodyIsAsked() async throws {
        try keys.remove()
        let entry = entry()
        await #expect(throws: EntryProblem(.refused(ServiceProblem.signInAgain.words))) { _ = try await entry.enter() }
        try keys.keep(keys.make())
        keys.refuse()
        await #expect(throws: EntryProblem(.refused(ServiceProblem.noKey.words))) { _ = try await entry.enter() }
        #expect(service.asked.isEmpty)
    }

    @Test func aServerThatOthersCanListenInOnIsNotUsed() async {
        for url in ["ws://gateway.example.com/agent", "ws://127.0.0.1:8765/agent", "nonsense://x"] {
            service.answer("POST /v1/connect", .ok(#"{"url":"\#(url)","grant":"sg_x","session":null}"#))
            await #expect(throws: EntryProblem(.refused(ServiceProblem.mistake("bad_address").words)), "\(url)") { _ = try await entry().enter() }
        }
    }

    // MARK: Saying whose session it is

    @Test func namesTheSessionThatThePlatformOpened() async throws {
        await (try await entry().enter()).opened(Self.name)
        #expect(service.asked.last?.act == "POST /v1/sessions")
        #expect(service.asked.last?.body == ["session": Self.name])
    }

    @Test func namesNothingThatTheServiceKnowsAlready() async throws {
        service.answer("POST /v1/connect", FakeService.grant(session: Self.name))
        await (try await entry().enter()).opened(nil)
        #expect(service.count("POST /v1/sessions") == 0)
    }

    @Test func triesToNameItAFewTimesWithinHalfAMinute() async throws {
        service.answer("POST /v1/sessions", .no(503, "try_again"), .nothing, .ok("{}"))
        await (try await entry().enter()).opened(Self.name)
        #expect(service.count("POST /v1/sessions") == 3)
        service.answer("POST /v1/sessions", .nothing)
        await (try await entry().enter()).opened(Self.name)
        #expect(service.count("POST /v1/sessions") == 7)
        #expect(HostedEntry.claimWaits.reduce(.zero, +) < .seconds(20))
    }

    /// The service ends such a session after half a minute, so more of them would only use up the day.
    @Test(arguments: [nil, "short", "with a space in the name", "a/../../b-0123456789"]) func stopsIfTheSessionHasNoUsableName(_ name: String?) async throws {
        let entry = entry()
        await (try await entry.enter()).opened(name)
        #expect(service.count("POST /v1/sessions") == 0)
        await #expect(throws: EntryProblem(.refused(ServiceProblem.mistake("no_session_name").words))) { _ = try await entry.enter() }
        #expect(service.count("POST /v1/connect") == 1)
        // The person may press "Try again".
        _ = try await entry.enter()
        #expect(service.count("POST /v1/connect") == 2)
    }

    @Test func aGrantThatIsNotTakenIsNotTheFaultOfThePerson() {
        for status in [401, 403, 404] { #expect(entry().turnedAway(status: status) == .lost("The server did not let Maximus in")) }
    }
}
