import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import MaximusSignIn
import MaximusUI
import MaximusUpdate
import Network
import Testing

@testable import MaximusApp
@testable import MaximusSetup

#if HAS_CLIENT
    import MaximusSemafore
#endif

/// Choosing a server in setup, with the app's own model behind it. The computer is made up and tokens stay in memory.
@MainActor @Suite struct SetupServerTests {
    @MainActor final class Desk {
        let store = MemorySettings()
        let tokens = MemoryTokens()
        private(set) var wishes: [LiveWish] = []
        private(set) var model: AppModel!
        private(set) var setup: SetupModel!
        private(set) var connection: SetupConnection!

        init(
            core: @escaping @MainActor () -> any Core = { RustCore() }, canConnect: Bool = true, tokens other: (any TokenStoring)? = nil,
            clock: any SessionClock = ManualClock(), account: Account? = nil,
            link: @escaping @MainActor (ServerAccess) -> any ServerLink = { _ in SilentLink() }
        ) {
            model = AppModel(
                store: store, permissions: FakePermissions(), clock: clock, liveObstacle: nil, canConnect: canConnect,
                tokens: other ?? tokens, account: account
            ) { [unowned self] wish in
                wishes.append(wish)
                let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
                let session = Session(
                    core: core(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer,
                    link: wish.server.map(link) ?? SilentLink(), clock: clock, destination: "test")
                return LiveComputer(session: session, tryOut: nil, start: {}, end: {})
            }
            let updates = Updates(bundle: Bundle(for: MemorySettings.self), clock: clock) { .nothing }
            connection = SetupConnection(model: model, updates: updates, showPractice: {}, showSettings: {})
            setup = SetupModel(host: connection, store: MemoryProgress(), apps: PretendApps(), place: .installed)
            setup.go(to: .server)
        }

        /// As a person does it: choose, type and press Continue.
        func enter(_ address: String, token: String = "") {
            setup.go(to: .server)
            setup.choice = .mine
            setup.address = address
            setup.token = token
            setup.goOn()
        }
    }

    @Test func theHostedChoiceIsSavedWithoutAnAddress() {
        let desk = Desk(account: .pretend())
        #expect(desk.setup.serverChoices.contains(.semafore))
        desk.setup.choice = .semafore
        #expect(desk.model.settings.destination == .notChosen, "only Continue counts")
        desk.setup.goOn()
        #expect(desk.setup.step != .server, "nobody has to sign in to go on")
        #expect(desk.model.settings.destination == .semafore)
        #expect(desk.connection.connection == nil, "the practice window connects to nothing")
        desk.model.useThisComputer(true)
        desk.model.live?.session.connect()
        #expect(desk.connection.connection != nil)
    }

    @Test func withoutAServiceTheHostedChoiceIsNotShown() {
        let desk = Desk()
        #expect(!desk.setup.serverChoices.contains(.semafore))
        desk.model.choose(.semafore)
        desk.setup.go(to: .server)
        #expect(desk.setup.choice == .later && !desk.setup.hasServerEdits)
        // Looking again does not take back what the person chooses now.
        desk.setup.choice = .mac
        desk.setup.look()
        #expect(desk.setup.choice == .mac)
        desk.setup.goOn()
        #expect(desk.model.settings.destination == .thisMac)
    }

    /// Its key belongs in Settings, so setup only shows and keeps what was chosen there.
    @Test func setupKeepsTheOwnApp() {
        let desk = Desk()
        #expect(!desk.setup.serverChoices.contains(.ownApp))
        desk.model.choose(.ownApp)
        desk.setup.go(to: .server)
        #expect(desk.setup.serverChoices.contains(.ownApp) && desk.setup.choice == .ownApp && !desk.setup.hasServerEdits)
        desk.setup.goOn()
        #expect(desk.model.settings.destination == .ownApp)
    }

    final class SilentLink: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) {}
        func send(_ frame: CapturedFrame) {}
        func send(samples: [Float]) {}
        func drop(_ why: Dropping) {}
    }

    private struct LockedTokens: TokenStoring {
        struct Locked: Error {}
        func token(for place: ServerPlace) throws -> ServerToken? { throw Locked() }
        func save(_ token: ServerToken?, for place: ServerPlace) throws { throw Locked() }
    }

    /// The person said no when macOS asked whether Maximus may read it.
    private struct UnreadableTokens: TokenStoring {
        func token(for place: ServerPlace) throws -> ServerToken? { throw LockedTokens.Locked() }
        func save(_ token: ServerToken?, for place: ServerPlace) throws {}
    }

    // MARK: Saving

    @Test func theServerAndItsTokenReachTheApp() throws {
        let desk = Desk()
        desk.enter(" maximus.example.com ", token: "made-up-token")
        #expect(desk.setup.step == .hiddenApps && desk.setup.token.isEmpty)
        #expect(desk.model.settings.destination == .server(address: "maximus.example.com"))
        #expect(desk.tokens.token(for: try ServerPlace("maximus.example.com")) == (try ServerToken("made-up-token")))
        #expect(desk.wishes.isEmpty && desk.connection.connection == nil, "nothing connects while practising")
    }

    @Test func anAddressWithoutEncryptionIsOnlyForThisMac() {
        let desk = Desk()
        for address in ["ws://maximus.example.com", "http://192.168.1.5:8765", "ws://127.0.0.1.example.com"] {
            desk.enter(address, token: "made-up-token")
            #expect(desk.setup.step == .server && desk.setup.serverProblem == ServerPlace.Problem.notEncrypted.words, "\(address)")
            #expect(desk.model.settings.destination == .notChosen)
        }
        desk.enter("ws://127.0.0.1:8765")
        #expect(desk.setup.step == .hiddenApps && desk.setup.serverProblem == nil)
        #expect(desk.model.server?.isThisComputer == true)
    }

    @Test func aTokenThatCannotBeSentIsSaidAndNothingChanges() {
        let desk = Desk()
        desk.enter("maximus.example.com", token: "two words")
        #expect(desk.setup.step == .server && desk.setup.serverProblem == ServerToken.Unusable.spaces.words)
        #expect(desk.model.settings.destination == .notChosen)
    }

    @Test func aLockedKeychainIsSaid() {
        let desk = Desk(tokens: LockedTokens())
        desk.enter("maximus.example.com", token: "made-up-token")
        #expect(desk.setup.step == .server && desk.setup.serverProblem != nil)
    }

    @Test func aTokenThatCannotBeReadIsSaidAndHoldsNobodyUp() {
        let desk = Desk(tokens: UnreadableTokens())
        desk.model.useThisComputer(true)
        desk.enter("maximus.example.com", token: "made-up-token")
        #expect(desk.setup.step == .hiddenApps && desk.wishes.count == 2)
        for _ in 0..<3 {
            desk.setup.go(to: .server)
            desk.setup.goOn()
        }
        #expect(desk.wishes.count == 2, "nothing is started again")
        guard case .refused(let why) = desk.connection.connection else { return #expect(Bool(false), "setup does not say it") }
        #expect(why.contains("Keychain"))
    }

    @Test func aMistakeThatWasPutRightIsGoneInSettingsToo() {
        let desk = Desk()
        for good in ["maximus.example.com", nil] {
            if let good { desk.enter(good) } else { desk.model.choose(.thisMac) }
            desk.enter("ws://maximus.example.com")
            #expect(desk.model.serverProblem != nil)
            if let good { desk.enter(good) } else {
                desk.setup.choice = .mac
                desk.setup.goOn()
            }
            #expect(desk.setup.step == .hiddenApps && desk.model.serverProblem == nil)
        }
    }

    @Test func theSameServerWrittenAnotherWayEndsNoTask() {
        let link = SilentLink()
        let desk = Desk(link: { _ in link })
        desk.enter("maximus.example.com")
        desk.model.useThisComputer(true)
        link.onEvent?(.link(.connected))
        for address in ["wss://maximus.example.com", "Maximus.example.com", "https://maximus.example.com/agent"] {
            desk.enter(address)
            #expect(desk.setup.step == .hiddenApps && desk.wishes.count == 1, "\(address)")
        }
        desk.enter("maximus.example.com", token: "made-up-token")
        #expect(desk.wishes.count == 2, "a new token needs a new connection")
        link.onEvent?(.link(.refused("The token was not accepted.")))
        desk.enter("wss://maximus.example.com")
        #expect(desk.wishes.count == 3, "and trying again is wanted here")
    }

    @Test func closingSetupChangesNothing() {
        let desk = Desk()
        desk.enter("maximus.example.com")
        desk.model.useThisComputer(true)
        desk.setup.go(to: .server)
        desk.setup.address = "other.exam"
        desk.setup.token = "made-up-token"
        desk.setup.closed()
        #expect(desk.wishes.count == 1 && desk.model.settings.destination == .server(address: "maximus.example.com"))
        #expect((try? ServerPlace("other.exam")).flatMap { desk.tokens.token(for: $0) } == nil)
    }

    /// Changing the settings alone would leave the old connection in place.
    @Test func anotherServerIsAnotherConnection() {
        let desk = Desk()
        desk.enter("maximus.example.com")
        desk.model.useThisComputer(true)
        #expect(desk.wishes.last?.server?.place.words == "maximus.example.com")
        desk.setup.go(to: .server)
        desk.setup.choice = .mac
        desk.setup.goOn()
        #expect(desk.wishes.count == 2 && desk.wishes.last?.server?.place == .thisMac)
        desk.setup.go(to: .server)
        desk.setup.choice = .later
        desk.setup.goOn()
        #expect(desk.wishes.count == 3 && desk.wishes[2].server == nil && desk.connection.connection == nil)
    }

    @Test func withoutTheClientLibraryNothingConnectsAndTheChoiceIsKept() {
        let desk = Desk(canConnect: false)
        #expect(!desk.connection.canConnect && !desk.connection.takesToken)
        desk.enter("ws://maximus.example.com")
        #expect(desk.setup.serverProblem == ServerPlace.Problem.notEncrypted.words, "it is checked all the same")
        desk.enter("maximus.example.com")
        desk.model.useThisComputer(true)
        #expect(desk.model.settings.destination == .server(address: "maximus.example.com"))
        #expect(desk.wishes.last?.server == nil && desk.connection.connection == nil)
    }

    // MARK: How it stands

    private final class BrokenCore: Core {
        func handle(_ eventJSON: String, nowMs: UInt64) -> String { "not json" }
    }

    /// Nothing is wrong with the Keychain then.
    @Test func aCoreThatFailedIsSaidAsWhatItIs() {
        let desk = Desk(core: { BrokenCore() })
        desk.enter("maximus.example.com", token: "made-up-token")
        desk.model.useThisComputer(true)
        desk.model.session.submit("Hello")
        #expect(desk.model.session.hasFailed)
        guard case .refused(let why) = desk.connection.connection else { return #expect(Bool(false), "setup does not say it") }
        #expect(why.contains("restarted") && !why.contains("Keychain") && !why.contains("token"))
    }

    @Test func setupSaysHowTheConnectionStands() {
        let link = SilentLink()
        let desk = Desk(link: { _ in link })
        desk.enter("maximus.example.com", token: "made-up-token")
        desk.model.useThisComputer(true)
        for state in [LinkState.connecting, .refused("The token was not accepted"), .tryingAgain("The server did not answer"), .resting, .connected] {
            link.onEvent?(.link(state))
            #expect(desk.connection.connection == state)
        }
    }

    /// An update may be installed while nothing runs, whether or not there is a connection for it.
    @Test func aRestingConnectionIsNoFailure() {
        let link = SilentLink()
        let desk = Desk(link: { _ in link })
        desk.enter("maximus.example.com", token: "made-up-token")
        desk.model.useThisComputer(true)
        link.onEvent?(.link(.tryingAgain("The server did not answer")))
        link.onEvent?(.connection(up: false))
        #expect(desk.model.doing == .offline)
        link.onEvent?(.link(.resting))
        #expect(desk.model.doing == .nothing)
    }

    #if HAS_CLIENT
        private func state(of desk: Desk, is wanted: (LinkState) -> Bool) async throws -> Bool {
            for _ in 0..<1500 {
                if let state = desk.connection.connection, wanted(state) { return true }
                try await Task.sleep(for: .milliseconds(10))
            }
            return false
        }

        private func realDesk() -> Desk {
            let clock = SystemClock()
            return Desk(clock: clock) { ServerConnection.semafore(to: $0.place, token: $0.token, clock: clock) }
        }

        /// The real client library, and something on this Mac that turns everybody away as a server does with a wrong token.
        @Test func aRefusedTokenIsSaidInSetup() async throws {
            let door = try await ClosedDoor()
            let desk = realDesk()
            desk.enter("127.0.0.1:\(door.port)", token: "made-up-token")
            desk.model.useThisComputer(true)
            #expect(try await state(of: desk) { if case .refused = $0 { true } else { false } })
            #expect(door.heard.contains("made-up-token"), "it was really asked")
            desk.model.useThisComputer(false)
            #expect(desk.connection.connection == nil)
        }

        @Test func aServerThatIsNotThereIsSaidInSetup() async throws {
            let door = try await ClosedDoor()
            let port = door.port
            await door.close()
            let desk = realDesk()
            desk.enter("127.0.0.1:\(port)")
            desk.model.useThisComputer(true)
            #expect(try await state(of: desk) { if case .tryingAgain = $0 { true } else { false } })
            desk.model.useThisComputer(false)
        }
    #endif
}

#if HAS_CLIENT
    /// Answers 401 to everybody, on a free port of this Mac only.
    final class ClosedDoor: @unchecked Sendable {
        private let listener: NWListener
        private let queue = DispatchQueue(label: "closed-door")
        private let lock = NSLock()
        private var text = ""
        var heard: String { lock.withLock { text } }
        var port: UInt16 { listener.port?.rawValue ?? 0 }

        init() async throws {
            let parameters = NWParameters.tcp
            parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
            listener = try NWListener(using: parameters)
            listener.newConnectionHandler = { [weak self] in self?.answer($0) }
            await change(to: { state in
                switch state {
                case .ready, .failed: true
                default: false
                }
            }) { self.listener.start(queue: self.queue) }
            try #require(port != 0, "nothing could listen on this Mac")
        }

        func close() async {
            await change(to: { $0 == .cancelled }) { self.listener.cancel() }
        }

        private func change(to isReached: @escaping @Sendable (NWListener.State) -> Bool, _ start: @escaping @Sendable () -> Void) async {
            await withCheckedContinuation { done in
                queue.async {
                    self.listener.stateUpdateHandler = { state in
                        guard isReached(state) else { return }
                        self.listener.stateUpdateHandler = nil
                        done.resume()
                    }
                    start()
                }
            }
        }

        private func answer(_ connection: NWConnection) {
            connection.start(queue: queue)
            connection.receive(minimumIncompleteLength: 1, maximumLength: 8192) { [weak self] data, _, _, _ in
                guard let self else { return }
                lock.withLock { self.text += String(decoding: data ?? Data(), as: UTF8.self) }
                let words = "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                connection.send(content: Data(words.utf8), completion: .contentProcessed { _ in connection.cancel() })
            }
        }
    }
#endif
