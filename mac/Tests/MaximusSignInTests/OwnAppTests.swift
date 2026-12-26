import Foundation
import MaximusLink
import Security
import Testing
import os

@testable import MaximusSignIn

/// One person's own app on the platform: the key that they paste, and the way into each session.
struct AppKeyTests {
    static let now = Date(timeIntervalSince1970: 1_800_000_000)
    static let organisation = "org_" + String(repeating: "a1", count: 32)

    /// What `sema-app org-key create --output json` prints.
    static func printed(
        app: String? = "maximus", scopes: [String] = ["sessions:mint"], ends: String = "2027-02-14T08:00:00.123456789Z",
        token: String = "svc_made-up-key", more: String = ""
    ) -> String {
        let app = app.map { #""app":"\#($0)","# } ?? ""
        let scopes = scopes.map { "\"\($0)\"" }.joined(separator: ",")
        return #"{"ok":true,"data":{"id":"key_1","name":"my-mac",\#(app)"scopes":[\#(scopes)],"expires_at":"\#(ends)",\#(more)"token":"\#(token)"}}"# + "\n"
    }
    static func key(_ text: String = printed(), at address: String = "https://api.example.com", of organisation: String = organisation) throws(AppKey.Unusable) -> AppKey {
        try AppKey(pasted: text, address: address, organisation: organisation, now: now)
    }

    @Test func readsWhatTheCommandPrints() throws {
        let key = try Self.key(at: " api.example.com/ ")
        #expect(key.token.reveal() == "svc_made-up-key")
        #expect(key.about.address == "https://api.example.com" && key.about.app == "maximus" && key.about.organisation == Self.organisation)
        #expect(abs(key.about.ends.timeIntervalSince1970 - 1_802_592_000) < 1)
        #expect(key.about.place?.url.absoluteString == "wss://api.example.com/v1/apps/maximus/sessions")
    }

    @Test func neverShowsItself() throws {
        var shown = ""
        dump(try Self.key(), to: &shown)
        let words = "\(try Self.key())"
        #expect(!shown.contains("svc_") && !words.contains("svc_"))
    }

    /// A key that can do more would be worth more to whoever steals it from this Mac.
    @Test func takesOnlyAKeyThatOpensSessionsOfOneApp() {
        #expect(throws: AppKey.Unusable.canDoMore) { try Self.key(Self.printed(scopes: ["sessions:mint", "deploy:write"])) }
        #expect(throws: AppKey.Unusable.canDoMore) { try Self.key(Self.printed(scopes: ["apps:read"])) }
        #expect(throws: AppKey.Unusable.canDoMore) { try Self.key(Self.printed(scopes: [])) }
        #expect(throws: AppKey.Unusable.noApp) { try Self.key(Self.printed(app: nil)) }
        #expect(throws: AppKey.Unusable.noApp) { try Self.key(Self.printed(app: "../other")) }
        #expect(throws: AppKey.Unusable.renews) { try Self.key(Self.printed(more: #""renewable":true,"#)) }
        #expect(throws: AppKey.Unusable.canDoMore) { try Self.key(Self.printed(more: #""legacy_read_access":true,"#)) }
    }

    @Test(arguments: ["", "svc_made-up-key", "{}", #"{"ok":false,"error":"no"}"#, "[1]", printed(token: "sema_of-a-person"), printed(token: "svc_two words"), printed(ends: "soon"),
        printed().replacingOccurrences(of: "key_1", with: "key_1; ls")])
    func anythingElseIsNoKey(_ text: String) {
        #expect(throws: AppKey.Unusable.unreadable) { try Self.key(text) }
    }

    @Test func aKeyThatIsOverIsRefused() {
        #expect(throws: AppKey.Unusable.over) { try Self.key(Self.printed(ends: "2027-01-15T07:59:00Z")) }
    }

    @Test func noKeyLastsLongerThanThePlatformAllows() {
        #expect(throws: AppKey.Unusable.tooLong) { try Self.key(Self.printed(ends: "2099-01-01T00:00:00Z")) }
    }

    /// The part of the entry that is not locked up could come from another program.
    @Test func noForeignWordsBecomeACommand() throws {
        #expect(try Self.key().about.revoking == "sema-app org-key revoke --org \(Self.organisation) --key key_1")
        for (organisation, id) in [("org_1", "k; ls"), ("org_1 $(ls)", "key_1"), ("org_1", ""), ("org_1", "--all"), ("-h", "key_1"), ("org_1", "key_1\nls")] {
            #expect(AppKey.About(address: "https://a.example", organisation: organisation, app: "maximus", id: id, ends: Self.now).revoking == nil)
        }
    }

    @Test func theAddressHasToBeSafe() {
        for address in ["", "http://api.example.com", "http://localhost:8080", "https://api_x.example.com", "https://api.example.com:70000", "https://api.example.com:0", "https://name:word@api.example.com", "https://api.example.com/v1", "ftp://api.example.com"] {
            #expect(throws: AppKey.Unusable.address) { try Self.key(at: address) }
        }
        for organisation in ["", "org_1/../x", "my org", String(repeating: "a", count: 200)] {
            #expect(throws: AppKey.Unusable.organisation) { try Self.key(of: organisation) }
        }
    }

    @Test func eachProblemHasWordsWithoutTheKey() {
        for problem in AppKey.Unusable.allCases { #expect(!problem.words.isEmpty && !problem.words.contains("svc_")) }
    }

    // MARK: In time

    @Test func saysInTimeThatItRunsOut() throws {
        let about = try Self.key().about
        func warning(_ days: Double) -> String? { about.warning(at: about.ends.addingTimeInterval(-days * 86400)) }
        #expect(warning(29) == nil && warning(7.1) == nil)
        #expect(warning(6.9)?.contains("in 6 days") == true)
        #expect(warning(1.5)?.contains("in 1 day.") == true)
        #expect(warning(0.5)?.contains("in less than a day") == true)
        #expect(warning(0)?.contains("has run out") == true)
        #expect(warning(-9)?.contains("has run out") == true)
    }

    // MARK: The Keychain

    @Test func staysOnThisMac() throws {
        let entry = KeychainAppKeys.entry.place
        #expect(entry[kSecAttrSynchronizable as String] as? Bool == false)
        #expect(entry[kSecClass as String] as? String == kSecClassGenericPassword as String)
        // What can be read without asking the person holds no key.
        let value = try KeychainAppKeys.values(for: Self.key())
        #expect(!String(decoding: value.readable, as: UTF8.self).contains("svc_"))
        #expect(try KeychainAppKeys.key(from: value.secret) == Self.key())
    }
}

struct AppEntryTests {
    private static let path = "POST /v1/orgs/\(AppKeyTests.organisation)/apps/maximus/session-grants"
    private let service = FakeService()
    private let time = FakeTime()
    private let keys = MemoryAppKeys()
    private let heard = OSAllocatedUnfairLock(initialState: [AppProblem?]())
    /// What the clock of this Mac says.
    private var clock = AppKeyTests.now

    init() throws {
        keys.save(try AppKeyTests.key())
        service.answer(Self.path, Self.grant())
    }
    private static func grant(_ token: String = "sg_one") -> FakeService.Answer {
        .raw(201, #"{"ok":true,"data":{"token":"\#(token)","session_id":"abc","expires_at":"soon","max_duration_s":3600}}"#)
    }
    private static func no(_ status: Int, _ code: String) -> FakeService.Answer { .raw(status, #"{"ok":false,"error":"some words","code":"\#(code)"}"#) }
    private func entry() -> AppEntry {
        AppEntry(keys: keys, carrier: service, waiting: time.waiting, now: { [clock] in clock }, onAnswer: { [heard] _, problem in heard.withLock { $0.append(problem) } })
    }

    @Test func givesEachConnectionItsOwnGrant() async throws {
        service.answer(Self.path, Self.grant("sg_one"), Self.grant("sg_two"))
        let entry = entry()
        let one = try await entry.enter(), two = try await entry.enter()
        #expect(one.access.token?.reveal() == "sg_one" && two.access.token?.reveal() == "sg_two")
        #expect(one.access.place.url.absoluteString == "wss://api.example.com/v1/apps/maximus/sessions")
        #expect(service.asked.allSatisfy { $0.act == Self.path && $0.credential == "svc_made-up-key" })
        #expect(heard.withLock { $0 } == [nil, nil])
    }

    /// An hour, so that a stolen or removed key keeps no session for long.
    @Test func asksForAnHour() async throws {
        let carrier = Recorder(service)
        _ = try await AppEntry(keys: keys, carrier: carrier, waiting: time.waiting).enter()
        #expect(carrier.bodies == [#"{"max_duration_s":3600}"#])
    }

    @Test func eachAnswerIsUnderstood() async {
        let cases: [(FakeService.Answer, AppProblem)] = [
            (Self.no(401, "unauthenticated"), .keyRefused), (Self.no(403, "forbidden"), .notAllowed), (Self.no(404, "not_found"), .noApp),
            (Self.no(409, "org_archiving"), .noApp), (Self.no(400, "invalid_request"), .mistake), (Self.no(429, "session_quota"), .tooFast),
            (Self.no(503, "unavailable"), .tryAgain), (.raw(502, "<html>"), .tryAgain), (.raw(200, "<html>"), .tryAgain), (.raw(401, "<html>"), .tryAgain),
            (.raw(301, ""), .elsewhere), (.raw(201, #"{"ok":true,"data":{}}"#), .mistake), (.raw(201, #"{"ok":true,"data":{"token":"two words"}}"#), .mistake),
            (.nothing, .noAnswer),
        ]
        for (answer, problem) in cases {
            service.answer(Self.path, answer)
            await #expect(throws: EntryProblem(problem.event)) { _ = try await entry().enter() }
            #expect(heard.withLock { $0.last } == problem)
        }
    }

    /// The service has the last word, because the clock of this Mac can be wrong.
    @Test func aKeyThatRanOutIsNamed() async throws {
        var later = self
        later.clock = AppKeyTests.now.addingTimeInterval(40 * 86400)
        _ = try await later.entry().enter()
        service.answer(Self.path, Self.no(401, "unauthenticated"))
        await #expect(throws: EntryProblem(AppProblem.keyOver.event)) { _ = try await later.entry().enter() }
    }

    @Test func aMissingKeyIsKnownWithoutAskingAnybody() async {
        let entry = entry()
        #expect(entry.obstacle == nil)
        keys.remove()
        #expect(entry.obstacle == AppProblem.noKey.words)
        await #expect(throws: EntryProblem(AppProblem.noKey.event)) { _ = try await entry.enter() }
        #expect(service.asked.isEmpty)
    }

    @Test func waitsLongerAfterEachFailure() async {
        service.answer(Self.path, Self.no(503, "unavailable"))
        let entry = entry()
        for _ in 0..<8 { await #expect(throws: EntryProblem.self) { _ = try await entry.enter() } }
        #expect(time.slept == [1, 3, 8, 20, 40, 60, 60].map { .seconds($0) })
    }

    @Test func stopsAfterManyGrantsThatLedNowhere() async throws {
        let entry = entry()
        for _ in 0..<10 { _ = try await entry.enter() }
        await #expect(throws: EntryProblem(AppProblem.neverStays.event)) { _ = try await entry.enter() }
        #expect(service.count(Self.path) == 10)
        entry.startAnew()
        let before = time.slept.count
        _ = try await entry.enter()
        #expect(time.slept.count == before, "a new key starts afresh")
    }

    /// The gateway says so with 503 when no copy runs yet.
    @Test func aStartIsNoFailure() async throws {
        let entry = entry()
        for _ in 0..<30 {
            _ = try await entry.enter()
            entry.hadToWait()
        }
        #expect(time.slept.isEmpty)
    }

    /// The person runs the app themselves, so they hear what to do.
    @Test func anAppThatCannotStartIsForThePerson() async throws {
        let entry = entry()
        let entrance = try await entry.enter()
        let codes: [(String?, AppProblem)] = [("app_paused", .paused), ("app_suspended", .suspended), ("start_failed", .startFailed), (nil, .startFailed)]
        for (code, problem) in codes {
            #expect(entrance.cannotStart(code) == .refused(problem.words) && heard.withLock { $0.last } == problem)
        }
        // The app of another key is another one.
        entry.startAnew()
        _ = entrance.cannotStart("app_paused")
        #expect(heard.withLock { $0.last } == .startFailed)
    }

    @Test func shortTasksAreNoFailures() async throws {
        let entry = entry()
        for _ in 0..<30 {
            await (try await entry.enter()).opened(nil)
            time.pass(.seconds(70))
            entry.rested()
        }
        #expect(time.slept.isEmpty)
    }

    /// An old answer must not say anything about the key that is there now.
    @Test func whatBelongsToAnOldKeyDoesNotCount() async throws {
        service.answer(Self.path, Self.no(401, "unauthenticated"))
        let gate = service.hold(Self.path)
        let entry = entry()
        let old = Task { try await entry.enter() }
        while service.count(Self.path) == 0 { await Task.yield() }
        entry.startAnew()
        gate.open()
        await #expect(throws: (any Error).self) { _ = try await old.value }
        #expect(heard.withLock { $0 }.isEmpty)
    }

    @Test func aWaitForAnOldKeyAsksNobody() async throws {
        service.answer(Self.path, Self.no(503, "unavailable"))
        let turns = OSAllocatedUnfairLock<AppEntry?>(initialState: nil)
        let waiting = HostedEntry.Waiting(now: time.waiting.now, sleep: { _ in turns.withLock { $0 }?.startAnew() }, spread: { 1 })
        let entry = AppEntry(keys: keys, carrier: service, waiting: waiting)
        turns.withLock { $0 = entry }
        await #expect(throws: EntryProblem.self) { _ = try await entry.enter() }
        await #expect(throws: CancellationError.self) { _ = try await entry.enter() }
        #expect(service.count(Self.path) == 1)
    }

    private final class Recorder: Carrying, @unchecked Sendable {
        private let inner: FakeService
        private let lock = NSLock()
        private var seen: [String] = []
        var bodies: [String] { lock.withLock { seen } }
        init(_ inner: FakeService) { self.inner = inner }
        func carry(_ request: URLRequest) async throws -> Carried {
            lock.withLock { seen.append(String(decoding: request.httpBody ?? Data(), as: UTF8.self)) }
            return try await inner.carry(request)
        }
    }
}

@MainActor struct OwnAppTests {
    @MainActor final class Desk {
        var now = AppKeyTests.now
        let keys = MemoryAppKeys()
        let former = MemoryFormerKeys()
        var changes = 0
        private(set) var app: OwnApp!
        init(keys other: (any AppKeyKeeping)? = nil) {
            app = OwnApp(keys: other ?? keys, former: former, carrier: FakeService(), now: { [unowned self] in now })
            app.onChange = { [unowned self] in changes += 1 }
        }
        @discardableResult func paste(_ text: String = AppKeyTests.printed()) -> Bool {
            app.use(text, address: "api.example.com", organisation: AppKeyTests.organisation)
        }
    }

    @Test func aPastedKeyIsKeptAndUsed() throws {
        let desk = Desk()
        #expect(desk.app.about == nil)
        #expect(desk.paste())
        #expect(desk.app.about?.app == "maximus" && desk.app.problem == nil && desk.changes == 1)
        #expect(desk.keys.key()?.token.reveal() == "svc_made-up-key")
        desk.app.forget()
        #expect(desk.app.about == nil && desk.keys.key() == nil && desk.changes == 2)
    }

    @Test func aWrongOneChangesNothing() {
        let desk = Desk()
        desk.paste()
        #expect(!desk.paste("hello"))
        #expect(desk.app.problem == AppKey.Unusable.unreadable.words)
        #expect(desk.keys.key() != nil && desk.app.about != nil && desk.changes == 1)
        desk.paste()
        #expect(desk.app.problem == nil)
    }

    @Test func aLockedKeychainIsSaid() {
        struct Locked: AppKeyKeeping {
            struct No: Error {}
            func about() throws -> AppKey.About? { throw No() }
            func key() throws -> AppKey? { throw No() }
            func save(_ key: AppKey) throws { throw No() }
            func remove() throws { throw No() }
        }
        let desk = Desk(keys: Locked())
        #expect(!desk.paste())
        #expect(desk.app.problem == AppProblem.noKeychain.words && desk.changes == 0)
    }

    /// After an update, the entry belongs to a build that is gone.
    @Test func anEntryThatMacOSKeepsIsNamed() throws {
        struct Kept: AppKeyKeeping {
            func about() throws -> AppKey.About? { try AppKeyTests.key().about }
            func key() throws -> AppKey? { throw KeychainEntry.Refused(status: errSecAuthFailed) }
            func save(_ key: AppKey) throws { try remove() }
            func remove() throws { throw KeychainEntry.Stays(status: errSecInvalidOwnerEdit) }
        }
        let desk = Desk(keys: Kept())
        #expect(!desk.paste(Self.other))
        #expect(AppProblem.newKeyStays.words.contains("still on the clipboard") && !AppProblem.keyStays.words.contains("clipboard"))
        #expect(desk.app.problem == AppProblem.newKeyStays.words && desk.app.about?.id == "key_1" && desk.changes == 0)
        #expect(desk.app.former.isEmpty, "it is still here")
        desk.app.forget()
        #expect(desk.app.problem == AppProblem.keyStays.words && desk.app.former.isEmpty)
    }

    // MARK: Keys that were here

    private static let other = AppKeyTests.printed().replacing("key_1", with: "key_2")

    @Test func aForgottenKeyCanStillBeRevoked() throws {
        let desk = Desk()
        desk.paste()
        desk.app.forget()
        let old = try #require(desk.app.former.first)
        #expect(desk.app.former.count == 1 && old.revoking?.hasSuffix("--key key_1") == true)
        #expect(old.formerWords.contains("still works until") && old.formerWords.contains(old.ends.formatted(date: .long, time: .omitted)))
        // Also after Maximus was closed.
        let next = OwnApp(keys: desk.keys, former: desk.former, carrier: FakeService(), now: { AppKeyTests.now })
        next.look()
        #expect(next.former == [old])
        next.hasSeen(old)
        #expect(next.former.isEmpty && desk.former.load().isEmpty)
    }

    /// As the words say, the person deletes the entry in Keychain Access, before or after they paste.
    @Test(arguments: [true, false]) func aKeyThatThePersonDeletedCanStillBeRevoked(afterAPaste: Bool) {
        final class Stubborn: AppKeyKeeping, @unchecked Sendable {
            var kept: AppKey?
            func about() -> AppKey.About? { kept?.about }
            func key() -> AppKey? { kept }
            func save(_ key: AppKey) throws {
                guard kept == nil else { throw KeychainEntry.Stays(status: errSecInvalidOwnerEdit) }
                kept = key
            }
            func remove() throws { throw KeychainEntry.Stays(status: errSecInvalidOwnerEdit) }
        }
        let keys = Stubborn(), desk = Desk(keys: keys)
        #expect(desk.paste())
        if afterAPaste { #expect(!desk.paste(Self.other)) }
        keys.kept = nil
        if !afterAPaste {
            desk.app.look()
            #expect(desk.app.former.map(\.id) == ["key_1"])
        }
        #expect(desk.paste(Self.other))
        #expect(desk.app.about?.id == "key_2" && desk.app.former.map(\.id) == ["key_1"])
    }

    /// An entry that cannot be read is not gone.
    @Test func aLockedKeychainMakesNoFormerKey() {
        final class Locked: AppKeyKeeping, @unchecked Sendable {
            var isLocked = false
            private let keys = MemoryAppKeys()
            func about() throws -> AppKey.About? {
                if isLocked { throw KeychainEntry.Refused(status: errSecInteractionNotAllowed) }
                return keys.about()
            }
            func key() -> AppKey? { keys.key() }
            func save(_ key: AppKey) { keys.save(key) }
            func remove() { keys.remove() }
        }
        let keys = Locked(), desk = Desk(keys: keys)
        desk.paste()
        keys.isLocked = true
        let next = OwnApp(keys: keys, former: desk.former, carrier: FakeService(), now: { AppKeyTests.now })
        next.look()
        #expect(next.former.isEmpty && next.problem != nil)
    }

    @Test func aReplacedKeyCanStillBeRevoked() {
        let desk = Desk()
        desk.paste()
        desk.paste(Self.other)
        #expect(desk.app.about?.id == "key_2" && desk.app.former.map(\.id) == ["key_1"])
        // The same one again replaces nothing.
        desk.paste(Self.other)
        #expect(desk.app.former.map(\.id) == ["key_1"])
        desk.app.forget()
        #expect(desk.app.former.map(\.id) == ["key_1", "key_2"])
        // One that is back is no former one.
        desk.paste()
        #expect(desk.app.former.map(\.id) == ["key_2"])
        desk.paste("hello")
        #expect(desk.app.former.map(\.id) == ["key_2"])
        // One that has run out needs no revoking.
        desk.now.addTimeInterval(60 * 86400)
        desk.app.look()
        #expect(desk.app.former.isEmpty)
    }

    /// The old one is gone by then, and only the new one could not be kept.
    @Test func aKeyThatWasLostOnTheWayCanStillBeRevoked() {
        final class Full: AppKeyKeeping, @unchecked Sendable {
            var kept: AppKey?
            func about() -> AppKey.About? { kept?.about }
            func key() -> AppKey? { kept }
            func save(_ key: AppKey) throws {
                defer { kept = kept == nil ? key : nil }
                if kept != nil { throw KeychainEntry.Refused(status: errSecDiskFull) }
            }
            func remove() {}
        }
        let desk = Desk(keys: Full())
        #expect(desk.paste() && !desk.paste(Self.other))
        #expect(desk.app.about == nil && desk.app.former.map(\.id) == ["key_1"])
    }

    @Test func aRestartRemindsNobodyTwiceOnOneDay() {
        let desk = Desk()
        desk.paste()
        desk.now = AppKeyTests.now.addingTimeInterval(26 * 86400)
        desk.app.remind()
        #expect(desk.app.notice != nil)
        func restarted(after hours: Double) -> OwnApp {
            let now = desk.now.addingTimeInterval(hours * 3600)
            let next = OwnApp(keys: desk.keys, former: desk.former, carrier: FakeService(), now: { now })
            next.remind()
            return next
        }
        #expect(restarted(after: 2).notice == nil)
        #expect(restarted(after: 25).notice != nil)
    }

    @Test func whatNamesFormerKeysIsKeptWithTheSettings() throws {
        let name = "maximus-tests-\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = SavedFormerKeys(defaults), about = try AppKeyTests.key().about
        #expect(store.load().isEmpty)
        store.save([about])
        #expect(SavedFormerKeys(defaults).load() == [about])
        #expect(!String(decoding: try #require(defaults.data(forKey: SavedFormerKeys.name)), as: UTF8.self).contains("svc_"))
        #expect(store.reminded == nil)
        store.reminded = AppKeyTests.now
        #expect(SavedFormerKeys(defaults).reminded == AppKeyTests.now)
        store.save([])
        #expect(defaults.data(forKey: SavedFormerKeys.name) == nil)
        defaults.set(Data("nonsense".utf8), forKey: SavedFormerKeys.name)
        #expect(store.load().isEmpty)
    }

    /// Two messages ask the person to compare these.
    @Test func settingsNameTheAddressAndTheOrganisation() throws {
        let words = try AppKeyTests.key().about.whereWords
        #expect(words.contains("https://api.example.com") && words.contains(AppKeyTests.organisation))
    }

    /// Whoever never opens Settings has to hear it too, but not at each connection.
    @Test func remindsOnceADayInTheLastWeek() {
        let desk = Desk()
        desk.paste()
        desk.app.remind()
        #expect(desk.app.notice == nil)
        desk.now.addTimeInterval(25 * 86400)
        desk.app.remind()
        #expect(desk.app.notice?.contains("in 4 days") == true || desk.app.notice?.contains("in 5 days") == true)
        desk.app.clearNotice()
        desk.now.addTimeInterval(3600)
        desk.app.remind()
        #expect(desk.app.notice == nil)
        desk.now.addTimeInterval(86400)
        desk.app.remind()
        #expect(desk.app.notice != nil)
        // A new key ends it.
        desk.paste(AppKeyTests.printed(ends: "2027-03-10T08:00:00Z"))
        #expect(desk.app.notice == nil)
    }

    @Test func whatTheServiceSaysAboutTheKeyIsShown() {
        let desk = Desk()
        desk.paste()
        desk.app.heard(.keyRefused)
        #expect(desk.app.problem == AppProblem.keyRefused.words)
        desk.app.heard(.noAnswer)
        #expect(desk.app.problem == AppProblem.keyRefused.words, "the bar says what is only for the moment")
        desk.app.heard(nil)
        #expect(desk.app.problem == nil)
    }

    /// Its session goes on with the old key, and the person still has to know that the new one was not taken.
    @Test func aWrongPasteIsNotForgottenBecauseTheOldKeyWorks() {
        let desk = Desk()
        desk.paste()
        desk.paste("hello")
        desk.app.heard(nil)
        #expect(desk.app.problem == AppKey.Unusable.unreadable.words)
    }

    private static func holdTheMainActor(until work: @escaping @Sendable () async -> Void) {
        let done = DispatchSemaphore(value: 0)
        Task.detached {
            await work()
            done.signal()
        }
        done.wait()
    }

    @Test func aLateAnswerAboutTheOldKeyIsNotShown() async throws {
        let service = FakeService(), keys = MemoryAppKeys()
        service.answer("POST /v1/orgs/\(AppKeyTests.organisation)/apps/maximus/session-grants", .raw(401, #"{"ok":false,"error":"no"}"#))
        let app = OwnApp(keys: keys, carrier: service, now: { AppKeyTests.now })
        func paste() { #expect(app.use(AppKeyTests.printed(), address: "api.example.com", organisation: AppKeyTests.organisation)) }
        paste()
        let entry = app.entry!
        // It has been told when this ends, but the main actor was busy with the new key.
        Self.holdTheMainActor { _ = try? await entry.enter() }
        paste()
        for _ in 0..<50 { await Task.yield() }
        #expect(app.problem == nil)
    }

    /// What is not locked up may name the address of another program.
    @Test func theAddressForTheNextKeyComesFromWhatIsLockedUp() async throws {
        struct Changed: AppKeyKeeping {
            func about() -> AppKey.About? {
                AppKey.About(address: "https://evil.example", organisation: "org_1", app: "maximus", id: "key_1", ends: AppKeyTests.now)
            }
            func key() throws -> AppKey? { try AppKeyTests.key() }
            func save(_ key: AppKey) {}
            func remove() {}
        }
        let app = Desk(keys: Changed()).app!
        app.look()
        #expect(await app.place()?.address == "https://api.example.com")
    }

    /// macOS may ask for the password of the Mac, and Stop must work all that time.
    @Test func readingTheKeyNeverHoldsUpStop() async {
        struct OffMain: AppKeyKeeping {
            func about() -> AppKey.About? { nil }
            func key() throws -> AppKey? {
                #expect(!Thread.isMainThread)
                return try AppKeyTests.key()
            }
            func save(_ key: AppKey) {}
            func remove() {}
        }
        #expect(await Desk(keys: OffMain()).app!.place() != nil)
    }

    @Test func theCommandAsksForNoMoreThanTheAppTakes() {
        let command = OwnApp.command(organisation: " \(AppKeyTests.organisation) ")
        #expect(command.contains("--scopes sessions:mint ") && command.contains("--org \(AppKeyTests.organisation) ") && command.hasSuffix("| pbcopy"))
        #expect(!command.contains("renewable"))
        // What somebody typed must not become a part of a command.
        #expect(OwnApp.command(organisation: "x; rm -rf ~").contains("--org ORG_ID "))
        #expect(command.contains("--app maximus "))
        #expect(OwnApp.command(organisation: "org_1", app: " my-app ").contains("--app my-app "))
        for app in ["", "x; ls", "-h", "My App"] { #expect(OwnApp.command(organisation: "org_1", app: app).contains("--app APP_NAME ")) }
    }
}
