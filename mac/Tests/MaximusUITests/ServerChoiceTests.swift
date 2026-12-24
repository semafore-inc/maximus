import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import Testing

@testable import MaximusUI

/// Choosing a server. The "computer" is the practice one, the link reaches nothing, and tokens stay in memory.
@MainActor struct ServerChoiceTests {
    @MainActor final class Desk {
        let store = MemorySettings()
        let tokens = MemoryTokens()
        var wishes: [LiveWish] = []
        var links: [Snapshots.NoLink] = []
        var ended = 0
        private(set) var model: AppModel!

        init(canConnect: Bool = true, tokens other: (any TokenStoring)? = nil, saved: AppSettings = AppSettings()) {
            store.save(saved)
            let clock = ManualClock()
            model = AppModel(
                store: store, permissions: FakePermissions(), clock: clock, liveObstacle: nil, canConnect: canConnect,
                tokens: other ?? tokens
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
        #expect(desk.wishes.isEmpty, "the practice window needs no server")
        desk.model.useThisComputer(true)
        #expect(desk.wishes[0].server == ServerAccess(place: try ServerPlace("example.com"), token: try ServerToken("made-up-token")))
        #expect(desk.model.server?.words == "example.com")
    }

    /// Nothing of the old session reaches another server.
    @Test func anotherServerIsAnotherStart() throws {
        let desk = Desk()
        desk.model.useServer(address: "example.com", token: "made-up-token")
        desk.model.useThisComputer(true)
        let old = desk.model.session
        #expect(desk.model.useServer(address: "example.org", token: ""))
        #expect(desk.ended == 1 && desk.model.session !== old && desk.links[0].onEvent == nil)
        #expect(desk.wishes[1].server?.place.words == "example.org")
        #expect(desk.wishes[1].server?.token == nil, "a token never goes to another server")
        desk.model.useServer(address: "example.com", token: "")
        #expect(desk.wishes[2].server?.token != nil, "it was kept for this one")
        desk.model.forgetToken()
        #expect(desk.wishes[3].server?.token == nil)
        desk.model.choose(.notChosen)
        #expect(desk.wishes[4].server == nil && desk.ended == 4)
    }

    @Test func aWrongAddressOrTokenChangesNothing() {
        let desk = Desk()
        desk.model.useServer(address: "example.com", token: "made-up-token")
        desk.model.useThisComputer(true)
        #expect(!desk.model.useServer(address: "ws://example.org", token: "another-token"))
        #expect(desk.model.serverProblem == ServerPlace.Problem.notEncrypted.words)
        #expect(!desk.model.useServer(address: "example.org", token: "two words"))
        #expect(desk.model.settings.destination == .server(address: "example.com"))
        #expect(desk.wishes.count == 1 && desk.ended == 0)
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
        saved.useThisComputer = true
        let desk = Desk(tokens: LockedTokens(), saved: saved)
        #expect(desk.wishes.count == 1 && desk.wishes[0].server == nil)
        #expect(desk.model.serverProblem != nil)
    }

    @Test func aBuildWithoutTheClientNeverSaysThatItConnects() {
        var saved = AppSettings()
        saved.destination = .thisMac
        saved.useThisComputer = true
        let desk = Desk(canConnect: false, saved: saved)
        #expect(desk.wishes[0].server == nil && desk.model.server == nil)
        #expect(desk.model.session.linkState.badge(isPractice: false, bar: .idle)?.words == "No server")
    }

    @Test func theBadgeTellsPracticeFromTheRealThing() {
        #expect(LinkState.connected.badge(isPractice: true, bar: .idle)?.words == "Practice")
        #expect(LinkState.connected.badge(isPractice: false, bar: .working)?.words == "Connected")
        #expect(LinkState.connected.badge(isPractice: false, bar: .offline) == nil)
        for state in [LinkState.connecting, .tryingAgain("x"), .refused("x")] {
            #expect(state.badge(isPractice: false, bar: .offline) == nil, "the bar's own words say it")
        }
    }
}
