import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import MaximusSignIn
import Testing

@testable import MaximusUI

/// Choosing a server. The "computer" is a made-up one, the link reaches nothing, and tokens stay in memory.
@MainActor struct ServerChoiceTests {
    @MainActor final class Desk {
        let store = MemorySettings()
        let tokens = MemoryTokens()
        var wishes: [LiveWish] = []
        var links: [Snapshots.NoLink] = []
        var ended = 0
        private(set) var model: AppModel!

        init(canConnect: Bool = true, tokens other: (any TokenStoring)? = nil, saved: AppSettings = AppSettings(), account: Account? = nil) {
            store.save(saved)
            let clock = ManualClock()
            model = AppModel(
                store: store, permissions: FakePermissions(), clock: clock, canConnect: canConnect,
                tokens: other ?? tokens, account: account
            ) { [unowned self] wish in
                wishes.append(wish)
                links.append(Snapshots.NoLink())
                let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
                return LiveComputer(
                    session: Session(
                        core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer,
                        link: links.last!, clock: clock, destination: "test"),
                    tryOut: nil, start: {}, end: { [unowned self] in ended += 1 })
            }
        }
    }

    @Test func savingConnectsToTheServerWithItsToken() throws {
        let desk = Desk()
        #expect(desk.model.useServer(address: " example.com ", token: "made-up-token"))
        #expect(desk.wishes.count == 2 && desk.wishes[0].server == nil, "it began without one")
        #expect(desk.wishes[1].server == ServerAccess(place: try ServerPlace("example.com"), token: try ServerToken("made-up-token")))
        #expect(desk.model.server?.words == "example.com")
    }

    /// Nothing of the old session reaches another server.
    @Test func anotherServerIsAnotherStart() throws {
        let desk = Desk()
        desk.model.useServer(address: "example.com", token: "made-up-token")
        let old = desk.model.session
        #expect(desk.model.useServer(address: "example.org", token: ""))
        #expect(desk.ended == 2 && desk.model.session !== old && desk.links[1].onEvent == nil)
        #expect(desk.wishes[2].server?.place.words == "example.org")
        #expect(desk.wishes[2].server?.token == nil, "a token never goes to another server")
        desk.model.useServer(address: "example.com", token: "")
        #expect(desk.wishes[3].server?.token != nil, "it was kept for this one")
        desk.model.forgetToken()
        #expect(desk.wishes[4].server?.token == nil)
        desk.model.choose(.notChosen)
        #expect(desk.wishes[5].server == nil && desk.ended == 5)
    }

    @Test func aWrongAddressOrTokenChangesNothing() {
        let desk = Desk()
        desk.model.useServer(address: "example.com", token: "made-up-token")
        #expect(!desk.model.useServer(address: "ws://example.org", token: "another-token"))
        #expect(desk.model.serverProblem == ServerPlace.Problem.notEncrypted.words)
        #expect(!desk.model.useServer(address: "example.org", token: "two words"))
        #expect(desk.model.settings.destination == .server(address: "example.com"))
        #expect(desk.wishes.count == 2 && desk.ended == 1)
    }

    @Test func theTokenIsNotInTheSettings() throws {
        let desk = Desk()
        desk.model.useServer(address: "example.com", token: "made-up-token")
        #expect(!String(decoding: try JSONEncoder().encode(desk.store.load()), as: UTF8.self).contains("made-up"))
        #expect(desk.model.session.log.allSatisfy { !$0.contains("made-up") })
    }

    private struct LockedTokens: TokenStoring {
        struct Locked: Error {}
        func token(for place: ServerPlace) throws -> ServerToken? { throw Locked() }
        func save(_ token: ServerToken?, for place: ServerPlace) throws { throw Locked() }
    }

    @Test func aLockedKeychainIsSaidAndNothingConnects() {
        var saved = AppSettings()
        saved.destination = .server(address: "example.com")
        let desk = Desk(tokens: LockedTokens(), saved: saved)
        #expect(desk.wishes.count == 1 && desk.wishes[0].server == nil)
        #expect(desk.model.serverProblem != nil)
    }

    @Test func aBuildWithoutTheClientNeverSaysThatItConnects() {
        var saved = AppSettings()
        saved.destination = .thisMac
        let desk = Desk(canConnect: false, saved: saved)
        #expect(desk.wishes[0].server == nil && desk.model.server == nil)
        #expect(desk.model.session.linkState.badge(bar: .idle)?.words == "No server")
    }

    @Test func theBadgeSaysWhatIsConnected() {
        #expect(LinkState.connected.badge(bar: .working)?.words == "Connected")
        #expect(LinkState.connected.badge(bar: .offline) == nil)
        #expect(LinkState.resting.badge(bar: .offline)?.words == "Connects when you ask")
        for state in [LinkState.connecting, .tryingAgain("x"), .refused("x")] {
            #expect(state.badge(bar: .offline) == nil, "the bar's own words say it")
        }
    }

    // MARK: The hosted Maximus

    @Test func theHostedOneHasItsOwnWayIn() async throws {
        let account = Account.pretend()
        let desk = Desk(account: account)
        desk.model.choose(.semafore)
        #expect(desk.model.isHosted && desk.model.serverName == "Semafore")
        #expect(desk.wishes[1].server == nil)
        #expect(desk.wishes[1].hosted != nil)
        // Signing in or out starts a new connection.
        account.onChange()
        #expect(desk.wishes.count == 3 && desk.ended == 2)
    }

    @Test func aSignInChangesNothingForThoseWhoUseAnotherServer() throws {
        let account = Account.pretend(.signedIn)
        let desk = Desk(account: account)
        #expect(desk.model.useServer(address: "example.com", token: "made-up-token"))
        #expect(desk.wishes[1].hosted == nil && desk.wishes[1].server != nil)
        account.onChange()
        #expect(desk.wishes.count == 2)
    }

    /// Without the build setting, or without a connection, an old choice of it leads nowhere.
    @Test func withoutAServiceThereIsNoHostedChoice() {
        var saved = AppSettings()
        saved.destination = .semafore
        for desk in [Desk(saved: saved), Desk(canConnect: false, saved: saved, account: .pretend())] {
            #expect(desk.model.account == nil && !desk.model.isHosted && !desk.model.usesServer)
            #expect(desk.wishes[0].hosted == nil && desk.wishes[0].server == nil)
        }
    }
}

/// The About section of the settings.
@MainActor struct AboutModelTests {
    @Test func aCopyWithoutTheClientSaysSoBeforeTheAppFillsInTheRest() {
        let model = ServerChoiceTests.Desk(canConnect: false).model!
        #expect(model.about.app.last?.value == "built without it")
        #expect(model.about.notes.count == 1)
    }

    @Test func whatTheAppFillsInIsShown() {
        let model = ServerChoiceTests.Desk().model!
        model.build = BuildRevisions(version: "1.3.0", commit: "7a543c0aaaaabbbb", core: "0.1.0 (7a543c0aaaaa)", client: .built(protocolVersion: "1.0", revision: nil))
        #expect(model.about.summary.hasPrefix("Maximus: 1.3.0 (7a543c0aaaaa)\nCore: 0.1.0 (7a543c0aaaaa)\nClient library: protocol 1.0, revision unknown"))
        #expect(model.about.notes == ["Not connected to a server, so nothing is known about it."])
    }
}
