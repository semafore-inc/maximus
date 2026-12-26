import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusSignIn

#if HAS_CLIENT
    import MaximusSemafore
#endif

@MainActor @Suite(.serialized, .enabled(if: LocalService.isThere, LocalService.missing)) struct LocalServiceTests {
    private func account(_ local: LocalService, _ email: String = "ada@example.org", waiting: HostedEntry.Waiting = .init()) -> Account {
        Account(client: ServiceClient(service: local.service, carrier: WebCarrier()), keys: MemoryKeys(), page: QuietPage(email), waiting: waiting)
    }

    @Test func aWholeDayOfAnAccount() async throws {
        let local = try await LocalService()
        let mac = account(local), laptop = account(local)
        await mac.signIn()
        #expect(mac.problem == nil && mac.state == .signedIn)
        await laptop.signIn()
        await mac.readDevices()
        let devices = try #require(mac.devices)
        #expect(devices.map(\.isThis) == [false, true])
        #expect(abs(devices[0].since.timeIntervalSinceNow) < 60)

        // A session on a platform that names it only after it was opened.
        let name = "session-of-the-laptop"
        let entrance = try await laptop.entry.enter()
        #expect(entrance.access.token != nil)
        try await local.order(["open": .string(name)])
        await entrance.opened(name)
        try await local.order(["later": 35])
        #expect(local.ended.isEmpty, "it was claimed in time")

        await mac.remove(devices[0])
        #expect(mac.devices?.count == 1 && mac.problem == nil)
        #expect(local.ended == [name], "the session of a removed Mac ends at once")
        await #expect(throws: EntryProblem(.refused(ServiceProblem.signInAgain.words))) { _ = try await laptop.entry.enter() }
        try await until(5) { laptop.state == .signedOut }

        await mac.signOut()
        #expect(mac.state == .signedOut && mac.note == nil && mac.problem == nil)
        await mac.signIn()
        await mac.deleteEverything()
        #expect(mac.state == .signedOut && mac.problem == nil)
        await mac.signIn()
        await mac.readDevices()
        #expect(mac.devices?.count == 1)
    }

    @Test func thoseWhoMayNotComeInHearWhy() async throws {
        let local = try await LocalService()
        let stranger = account(local, "eve@elsewhere.example")
        await stranger.signIn()
        #expect(stranger.problem == ServiceProblem.notInvited.words)
        let ada = account(local)
        await ada.signIn()
        try await local.order(["block": "ada@example.org"])
        await #expect(throws: EntryProblem(.refused(ServiceProblem.signInAgain.words))) { _ = try await ada.entry.enter() }
        try await until(5) { ada.state == .signedOut }
        await ada.signIn()
        #expect(ada.problem == ServiceProblem.blocked.words)
    }

    @Test func aDayIsUsedUp() async throws {
        let local = try await LocalService(["limits": ["minutes_a_day": 1]])
        let ada = account(local, waiting: FakeTime().waiting)
        await ada.signIn()
        _ = try await ada.entry.enter()
        _ = try await ada.entry.enter()
        await #expect(throws: EntryProblem(.refused(ServiceProblem.dailyLimit.words))) { _ = try await ada.entry.enter() }
    }

    @Test func aClockThatIsWrongIsNamed() async throws {
        let local = try await LocalService()
        let ada = account(local)
        await ada.signIn()
        try await local.order(["later": 600])
        await ada.readDevices()
        #expect(ada.problem == ServiceProblem.wrongTime.words)
        #expect(ada.state == .signedIn)
    }

    /// The service sends the app away once, and from then on the app waits longer than the limit lasts.
    @Test func grantsThatLeadNowhereAreAskedForMoreAndMoreSlowly() async throws {
        let local = try await LocalService()
        let time = FakeTime()
        let ada = account(local, waiting: time.waiting)
        await ada.signIn()
        for _ in 0..<3 { _ = try await ada.entry.enter() }
        #expect(time.slept.reduce(.zero, +) == .seconds(4))
        // Three at once are the most that the service allows. Its own clock stands still here, so it goes on saying so.
        await #expect(throws: EntryProblem(ServiceProblem.tooFast.event)) { _ = try await ada.entry.enter() }
        await #expect(throws: EntryProblem(ServiceProblem.tooFast.event)) { _ = try await ada.entry.enter() }
        #expect(time.slept.suffix(2) == [.seconds(8), .seconds(20)])
    }

    #if HAS_CLIENT
        /// No sign-in service has a part in this: the app asks the platform itself.
        @Test func oneOwnAppIsReachedWithItsKeyAlone() async throws {
            let local = try await LocalService(["server": "semafore"])
            let keys = MemoryAppKeys()
            keys.save(try local.key())
            let entry = AppEntry(keys: keys, carrier: WebCarrier())
            let link = ServerConnection.semafore(through: entry, clock: SystemClock())
            var states: [LinkState] = [], ready = 0
            link.onEvent = { event in
                switch event {
                case .link(let state):
                    states.append(state)
                    if state == .connected { link.send(track: "maximus.hello", payload: ["v": 1, "epoch": 1]) }
                case .ready: ready += 1
                default: break
                }
            }
            link.connect()
            try await until(10) { ready == 1 }
            #expect(states == [.connecting, .connected])
            link.disconnect()
            // A key that the platform does not take, such as one that somebody revoked.
            keys.save(try local.key("svc_another"))
            await #expect(throws: EntryProblem(AppProblem.notAllowed.event)) { _ = try await entry.enter() }
        }

        /// Semafore does not say which grant opened which session, so the app has to, or the service ends the session.
        @Test func aSessionBehindTheGatewayIsMadeKnownInTime() async throws {
            let local = try await LocalService(["server": "semafore"])
            let ada = account(local)
            await ada.signIn()
            let link = ServerConnection.semafore(through: ada.entry, clock: SystemClock())
            var states: [LinkState] = [], ready = 0
            link.onEvent = { event in
                switch event {
                case .link(let state):
                    states.append(state)
                    if state == .connected { link.send(track: "maximus.hello", payload: ["v": 1, "epoch": 1]) }
                case .ready: ready += 1
                default: break
                }
            }
            link.connect()
            try await until(10) { ready == 1 }
            // Long enough for the name to get there.
            try await Task.sleep(for: .seconds(1))
            // The time to claim it starts when the service first sees it.
            try await local.order([:])
            try await local.order(["later": 35])
            try await Task.sleep(for: .seconds(1))
            #expect(states == [.connecting, .connected], "nobody ended it")
            await ada.signOut()
            try await until(10) { states.last == .refused(ServiceProblem.signInAgain.words) }
            link.disconnect()
        }

        /// From the press of the key until the server is ready, with everything on this Mac.
        @Test func openingTheBarMakesAConnectionSoon() async throws {
            let local = try await LocalService(["server": "own"])
            let ada = account(local)
            await ada.signIn()
            let link = UseLink(
                ServerConnection.semafore(through: ada.entry, clock: SystemClock()), entry: ada.entry,
                staying: Staying(isLive: false, quietMs: 300_000), clock: SystemClock())
            var ready = 0
            link.onEvent = { event in
                if event == .connection(up: true) { link.send(track: "maximus.hello", payload: ["v": 1, "epoch": 1]) }
                if case .ready = event { ready += 1 }
            }
            link.connect()
            #expect(ready == 0)
            var took: [Duration] = []
            for round in 1...8 {
                let start = ContinuousClock.now
                link.need(.soon)
                while ready < round, .now - start < .seconds(10) { try await Task.sleep(for: .milliseconds(1)) }
                took.append(.now - start)
                try #require(ready == round)
                // As after five quiet minutes. The screen is back at once.
                link.screen(isAway: true)
                link.screen(isAway: false)
                try await Task.sleep(for: .seconds(1))
            }
            print("From the key to a ready connection:", took.sorted().map { $0.formatted(.units(allowed: [.milliseconds])) })
        }

        /// The real client library and a real server, whose sessions last three seconds here.
        @Test func theConnectionGoesOnWhenASessionIsOver() async throws {
            let local = try await LocalService(["server": "own", "limits": ["seconds": 3]])
            let ada = account(local)
            let link = ServerConnection.semafore(through: ada.entry, clock: SystemClock())
            var states: [LinkState] = [], ready = 0
            link.onEvent = { event in
                switch event {
                case .link(let state):
                    states.append(state)
                    if state == .connected { link.send(track: "maximus.hello", payload: ["v": 1, "epoch": 1]) }
                case .ready: ready += 1
                default: break
                }
            }
            link.connect()
            try await until(5) { states.last == .refused(ServiceProblem.signInAgain.words) }
            await ada.signIn()
            link.connect()
            try await until(40) { ready == 3 }
            #expect(!states.dropFirst(2).contains { if case .refused = $0 { true } else { false } })
            await ada.signOut()
            try await until(20) { states.last == .refused(ServiceProblem.signInAgain.words) }
            link.disconnect()
        }
    #endif
}
