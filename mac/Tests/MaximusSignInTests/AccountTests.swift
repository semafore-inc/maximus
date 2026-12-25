import Foundation
import MaximusLink
import Testing

@testable import MaximusSignIn

@MainActor struct AccountTests {
    private let service = FakeService.working()
    private let page = FakePage()
    private let keys = MemoryKeys()
    private let account: Account
    private let changes = Counter()

    @MainActor final class Counter { var count = 0 }

    init() {
        account = Account(client: ServiceClient(service: hosted, carrier: service), keys: keys, page: page, waiting: FakeTime().waiting)
        account.onChange = { [changes] in changes.count += 1 }
    }

    private func device(_ id: String, this: Bool = false) -> SignedInDevice {
        SignedInDevice(id: id, isThis: this, since: Date(timeIntervalSince1970: 1), used: Date(timeIntervalSince1970: 2))
    }
    private static let other = String(repeating: "b", count: 43)

    @Test func doesNothingByItself() {
        account.look()
        #expect(account.state == .signedOut)
        #expect(service.asked.isEmpty && page.opened.isEmpty)
    }

    @Test func signsIn() async throws {
        await account.signIn()
        #expect(account.state == .signedIn)
        #expect(account.problem == nil)
        #expect(changes.count == 1)
        let key = try #require(try keys.key())
        #expect(service.asked.map(\.act) == ["GET /v1/sign-in", "POST /v1/devices"])
        #expect(service.asked[0].credential == nil)
        #expect(service.asked[1].head["kid"] as? String == key.device)
        #expect(service.asked[1].body["code"] == "the-code")
        #expect(FakePage.query(page.opened[0])["nonce"] == key.device)
    }

    @Test(arguments: [
        (403, "not_invited", ServiceProblem.notInvited), (403, "blocked", .blocked), (401, "sign_in_failed", .signInFailed), (429, "too_fast", .tooFast),
        (503, "try_again", .tryAgain), (401, "wrong_time", .wrongTime), (400, "bad_key", .mistake("bad_key")), (413, "too_large", .mistake("too_large")),
    ]) func saysWhyItDidNotWork(_ status: Int, _ code: String, _ problem: ServiceProblem) async throws {
        service.answer("POST /v1/devices", .no(status, code))
        await account.signIn()
        #expect(account.state == .signedOut)
        #expect(account.problem == problem.words)
        #expect(try !keys.hasKey())
        #expect(changes.count == 0)
        #expect(service.count("POST /v1/devices") == 1)
    }

    @Test func anAnswerToAnotherSignInIsNotUsed() async {
        page.answer = { _ in URL(string: "maximus://signed-in?code=stolen&state=other")! }
        await account.signIn()
        #expect(account.problem == ServiceProblem.noPage.words)
        #expect(service.count("POST /v1/devices") == 0)
    }

    @Test func canBeGivenUpAndBegunAgain() async throws {
        page.isStuck = true
        let first = Task { await account.signIn() }
        while page.opened.isEmpty { await Task.yield() }
        #expect(account.state == .signingIn)
        account.cancel()
        #expect(account.state == .signedOut)
        page.isStuck = false
        await account.signIn()
        await first.value
        #expect(account.state == .signedIn)
        #expect(try keys.hasKey())
        #expect(service.count("POST /v1/devices") == 1)
        #expect(changes.count == 1)
    }

    /// The answer of a sign-in that was given up comes all the same.
    @Test func aSignInThatWasGivenUpChangesNothingAnyMore() async throws {
        let gate = service.hold("GET /v1/sign-in")
        let first = Task { await account.signIn() }
        while service.asked.isEmpty { await Task.yield() }
        account.cancel()
        gate.open()
        await first.value
        #expect(page.opened.isEmpty)
        #expect(account.state == .signedOut && account.problem == nil)

        (page.isStuck, page.isTooLateToClose) = (true, true)
        let second = Task { await account.signIn() }
        while page.opened.isEmpty { await Task.yield() }
        account.cancel()
        try page.finish()
        await second.value
        #expect(account.state == .signedOut && account.problem == nil)
        #expect(try !keys.hasKey())
        #expect(service.count("POST /v1/devices") == 0)
        #expect(changes.count == 0)
    }

    /// The first one fails while the second one is under way.
    @Test func aFailureOfTheOldSignInDoesNotEndTheNewOne() async throws {
        service.answer("GET /v1/sign-in", .no(503, "try_again"), .ok(FakeService.invitation))
        let gate = service.hold("GET /v1/sign-in")
        let first = Task { await account.signIn() }
        while service.asked.isEmpty { await Task.yield() }
        account.cancel()
        page.isStuck = true
        let second = Task { await account.signIn() }
        while page.opened.isEmpty { await Task.yield() }
        gate.open()
        await first.value
        #expect(account.state == .signingIn && account.problem == nil)
        try page.finish()
        await second.value
        #expect(account.state == .signedIn)
        #expect(try keys.hasKey())
    }

    /// The service may have written this Mac down, although its answer never came. It has room for a few Macs only.
    @Test func aMacThatIsNotSignedInAfterAllDoesNotStayInTheList() async throws {
        service.answer("POST /v1/devices", .nothing)
        await account.signIn()
        #expect(account.problem == ServiceProblem.noAnswer.words)
        let name = try #require(service.asked[1].head["kid"] as? String)
        #expect(service.asked.map(\.act) == ["GET /v1/sign-in", "POST /v1/devices", "DELETE /v1/devices/\(name)"])
    }

    @Test func aKeychainThatSaysNoIsNamed() async {
        keys.refuse()
        await account.signIn()
        #expect(account.state == .signedOut)
        #expect(account.problem == ServiceProblem.noKey.words)
        #expect(service.asked.isEmpty)
    }

    // MARK: Devices

    @Test func showsAndRemovesDevices() async throws {
        await account.signIn()
        service.answer("GET /v1/devices", .ok(#"{"devices":[{"device":"a","this":true,"since":1,"used":2},{"device":"\#(Self.other)","this":false,"since":1,"used":2}]}"#))
        await account.readDevices()
        #expect(account.devices == [device("a", this: true), device(Self.other)])
        service.answer("DELETE /v1/devices/\(Self.other)", .ok("{}"))
        await account.remove(device(Self.other))
        #expect(account.devices == [device("a", this: true)])
        #expect(account.state == .signedIn)
        #expect(changes.count == 1)
    }

    @Test func aDeviceThatIsGoneAlreadyIsNoProblem() async {
        await account.signIn()
        service.answer("DELETE /v1/devices/\(Self.other)", .no(404, "no_such_device"))
        await account.remove(device(Self.other))
        #expect(account.problem == nil)
    }

    /// As when the person closes Settings.
    @Test func aQuestionThatNobodyWantsAnsweredIsNoProblem() async {
        await account.signIn()
        service.answer("GET /v1/devices", .nothing)
        let gate = service.hold("GET /v1/devices")
        let work = Task { await account.readDevices() }
        while service.count("GET /v1/devices") == 0 { await Task.yield() }
        work.cancel()
        gate.open()
        await work.value
        #expect(account.problem == nil)
        #expect(!account.isBusy)
    }

    @Test func aStrangeNameNeverBecomesAnAddress() async {
        await account.signIn()
        let before = service.asked.count
        await account.remove(device("../me"))
        #expect(service.asked.count == before)
        #expect(account.problem != nil)
    }

    // MARK: Out

    @Test func signsOut() async throws {
        await account.signIn()
        let name = try #require(try keys.key()).device
        service.answer("DELETE /v1/devices/\(name)", .ok("{}"))
        await account.signOut()
        #expect(account.state == .signedOut)
        #expect(account.note == nil && account.problem == nil)
        #expect(try !keys.hasKey())
        #expect(changes.count == 2)
    }

    @Test func signsOutWithoutTheService() async throws {
        await account.signIn()
        let name = try #require(try keys.key()).device
        service.answer("DELETE /v1/devices/\(name)", .nothing)
        await account.signOut()
        #expect(account.state == .signedOut)
        #expect(try !keys.hasKey())
        #expect(account.note?.contains("could not be told") == true)
    }

    @Test func signsOutWithAKeyThatCannotBeUsed() async throws {
        await account.signIn()
        keys.spoil()
        await account.readDevices()
        #expect(account.problem == ServiceProblem.noKey.words)
        await account.signOut()
        #expect(account.state == .signedOut)
        #expect(account.problem == nil)
        #expect(account.note?.contains("could not be told") == true)
        #expect(try !keys.hasKey())
        await account.signIn()
        #expect(account.state == .signedIn)
    }

    @Test func deletesEverythingOnlyWithTheService() async throws {
        await account.signIn()
        service.answer("DELETE /v1/me", .nothing, .ok("{}"))
        await account.deleteEverything()
        #expect(account.state == .signedIn)
        #expect(try keys.hasKey())
        #expect(account.problem == ServiceProblem.noAnswer.words)
        await account.deleteEverything()
        #expect(account.state == .signedOut)
        #expect(try !keys.hasKey())
        #expect(account.note?.contains("deleted") == true)
    }

    @Test func aSignInThatEndedElsewhereIsNoticed() async throws {
        await account.signIn()
        service.answer("POST /v1/connect", .no(401, "sign_in_again"))
        await #expect(throws: EntryProblem.self) { _ = try await account.entry.enter() }
        while account.state == .signedIn { await Task.yield() }
        #expect(try !keys.hasKey())
        #expect(account.problem?.contains("sign in again") == true)
        // The connection waits for the person, and nothing starts it anew by itself.
        #expect(changes.count == 1)
    }

    /// Settings looks again after each change, so the key alone must not count as a sign-in.
    @Test func aSignInThatEndedStaysEndedEvenIfTheKeyCannotBeRemoved() async throws {
        await account.signIn()
        keys.refuseToRemove()
        service.answer("GET /v1/devices", .no(401, "sign_in_again"))
        await account.readDevices()
        account.look()
        #expect(account.state == .signedOut)
        await account.readDevices()
        #expect(service.count("GET /v1/devices") == 1)
        await account.signIn()
        #expect(account.state == .signedIn)
    }

    /// The first session is still being made known when the person signs out and in again.
    @Test func aLateAnswerToTheOldSignInDoesNotEndTheNewOne() async throws {
        await account.signIn()
        service.answer("POST /v1/sessions", .no(401, "sign_in_again"))
        let gate = service.hold("POST /v1/sessions")
        let entrance = try await account.entry.enter()
        let old = Task { await entrance.opened("session-0123456789") }
        while service.count("POST /v1/sessions") == 0 { await Task.yield() }
        await account.signOut()
        await account.signIn()
        gate.open()
        await old.value
        _ = try await account.entry.enter()
        for _ in 0..<50 { await Task.yield() }
        #expect(account.state == .signedIn)
        #expect(try keys.hasKey())
    }

    @Test func aLateRefusalOfTheOldSignInDoesNotEndTheNewOne() async throws {
        await account.signIn()
        service.answer("POST /v1/connect", .no(401, "sign_in_again"))
        let gate = service.hold("POST /v1/connect")
        let old = Task { _ = try await account.entry.enter() }
        while service.count("POST /v1/connect") == 0 { await Task.yield() }
        await account.signOut()
        await account.signIn()
        gate.open()
        await #expect(throws: EntryProblem.self) { try await old.value }
        for _ in 0..<50 { await Task.yield() }
        #expect(account.state == .signedIn)
    }
}

struct WordsTests {
    private static let all: [ServiceProblem] = [
        .signInAgain, .signInFailed, .notInvited, .blocked, .dailyLimit, .tooFast, .tryAgain, .wrongTime, .mistake("bad_proof"), .noAnswer, .noKey, .noPage, .cancelled, .neverStays,
    ]
    @Test func eachProblemHasItsOwnClearSentence() {
        #expect(Set(Self.all.map(\.words)).count == Self.all.count)
        for problem in Self.all { #expect(problem.words.hasSuffix(".") || problem.words.hasSuffix("?")) }
    }

    @Test func theNewDayIsGivenInThePersonsOwnTime() {
        let evening = Date(timeIntervalSince1970: 1_800_000_000)  // 08:00 in UTC
        let text = ServiceProblem.nextDay(after: evening, in: TimeZone(secondsFromGMT: 3600)!, locale: Locale(identifier: "en_GB"))
        #expect(text.hasSuffix("1:00"))
    }
}
