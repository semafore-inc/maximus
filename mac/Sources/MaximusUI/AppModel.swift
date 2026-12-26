import AppKit
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusSignIn
import Observation

/// The real screen, microphone and input, joined to the Rust core. Made only after the person turns it on.
@MainActor public struct LiveComputer {
    public let session: Session
    /// Only without a server.
    public let tryOut: (any TryingOut)?
    public let start: @MainActor () -> Void
    public let end: @MainActor () -> Void
    /// The person changed which apps are hidden.
    public let hide: @MainActor (Set<String>) -> Void
    /// Whether the connection stays for the live view, for a server that is otherwise only connected while it is used.
    public let stay: @MainActor (Bool) -> Void
    public init(
        session: Session, tryOut: (any TryingOut)?, start: @escaping @MainActor () -> Void,
        end: @escaping @MainActor () -> Void, hide: @escaping @MainActor (Set<String>) -> Void = { _ in },
        stay: @escaping @MainActor (Bool) -> Void = { _ in }
    ) {
        self.hide = hide
        self.stay = stay
        self.session = session
        self.tryOut = tryOut
        self.start = start
        self.end = end
    }
}

/// What the person chose, when the real computer is turned on.
public struct LiveWish: Sendable {
    public let settings: AppSettings
    /// Nothing if no server is chosen, or if this build has no connection to one.
    public let server: ServerAccess?
    /// In place of `server` where each connection wants a new grant: at the hosted Maximus, and at the person's own app.
    public var hosted: (any ServerEntry)? = nil
}

/// What the bar, the windows and the menu share.
@MainActor @Observable public final class AppModel {
    public private(set) var settings: AppSettings
    public private(set) var demo: Demo?
    public private(set) var live: LiveComputer?
    public private(set) var session: Session
    public var isMinimised = false
    public var fieldText = "" { didSet { if oldValue.isEmpty, !fieldText.isEmpty { session.getReady() } } }
    /// Goes up when the field should take the keyboard.
    public private(set) var fieldRequests = 0
    /// Goes up when the approval card should take the keyboard.
    public private(set) var reviewRequests = 0
    public private(set) var problem: String?
    public private(set) var stopHint = false

    @ObservationIgnored public let permissions: any PermissionAsking
    /// Why the real computer cannot be used in this build, if it cannot.
    @ObservationIgnored public let liveObstacle: String?
    @ObservationIgnored public var onOpenSettings: () -> Void = {}
    @ObservationIgnored public var onOpenPractice: () -> Void = {}
    /// Registers a new shortcut, and says whether macOS gave it to Maximus.
    @ObservationIgnored public var onShortcut: (Shortcut) -> Bool = { _ in true }
    @ObservationIgnored private let store: any SettingsStoring
    @ObservationIgnored private let clock: any SessionClock
    @ObservationIgnored private let answersForPerson: Bool
    @ObservationIgnored private let makeLive: (LiveWish) throws -> LiveComputer
    /// Whether this build can connect to a server at all.
    @ObservationIgnored public let canConnect: Bool
    @ObservationIgnored private let tokens: any TokenStoring
    /// The sign-in at the hosted Maximus. Nothing if this build has none to offer.
    @ObservationIgnored public let account: Account?
    /// The person's own app at Semafore, for them alone. Nothing if this build cannot connect to it.
    @ObservationIgnored public let ownApp: OwnApp?
    /// What is wrong with the address or the token.
    public private(set) var serverProblem: String?
    /// Every new session has to know these three before it connects.
    @ObservationIgnored private var isAway: Bool
    @ObservationIgnored private var awayWhy: String?
    @ObservationIgnored private var isBarShown: Bool

    /// - Parameters:
    ///   - isAway: nobody can see the screen at the start, because it is locked or asleep.
    ///   - waitsForBar: no picture is sent before a bar is there to say so. Only without one does a test turn this off.
    public init(
        store: any SettingsStoring, permissions: any PermissionAsking, clock: any SessionClock,
        answersForPerson: Bool = false, liveObstacle: String?, canConnect: Bool = false,
        tokens: any TokenStoring = MemoryTokens(), account: Account? = nil, ownApp: OwnApp? = nil, isAway: Bool = false, waitsForBar: Bool = true,
        makeLive: @escaping (LiveWish) throws -> LiveComputer
    ) {
        let settings = store.load()
        let demo = Demo(clock: clock, answersForPerson: answersForPerson, settings: settings)
        self.store = store
        self.permissions = permissions
        self.clock = clock
        self.answersForPerson = answersForPerson
        self.liveObstacle = liveObstacle
        self.canConnect = canConnect
        self.tokens = tokens
        // Without a connection there is nothing to sign in for.
        self.account = canConnect ? account : nil
        self.ownApp = canConnect ? ownApp : nil
        self.makeLive = makeLive
        self.settings = settings
        self.demo = demo
        self.isAway = isAway
        isBarShown = !waitsForBar
        session = demo.session
        self.account?.onChange = { [weak self] in if self?.isHosted == true { self?.rebuild() } }
        self.ownApp?.onChange = { [weak self] in if self?.isOwnApp == true { self?.rebuild() } }
        if settings.useThisComputer { useThisComputer(true) }
    }

    // MARK: Settings

    public func change(_ change: (inout AppSettings) -> Void) {
        var next = settings
        change(&next)
        guard next != settings else { return }
        let old = settings
        settings = next
        // First of all, so that nothing more is read from it.
        if old.hiddenApps != next.hiddenApps { live?.hide(Set(next.hiddenApps)) }
        store.save(next)
        // The practice window keeps its own slow pace, so that the story can be followed.
        if live != nil {
            session.apply(given)
            stay()
        }
        if old.shortcut != next.shortcut { useShortcut() }
    }

    /// What counts now. Without a server nobody could see anything, so there is no live view.
    private var given: AppSettings {
        guard !usesServer else { return settings }
        var given = settings
        given.liveScreen = false
        return given
    }

    // MARK: The screen

    /// The person's own pause, which stays when the app starts again. Also ends one that Maximus made because the screen could
    /// not be read.
    public func pauseScreen(_ on: Bool) {
        guard live != nil else { return }
        change { $0.screenPaused = on }
        session.pauseScreen(on)
        stay()
    }

    /// In Settings, where the choice has the same plain words as in setup.
    public func chooseLive(_ on: Bool) { change { ($0.liveScreen, $0.askedLiveScreen) = (on, true) } }

    private func stay() { live?.stay(given.isLive && !session.isPaused && !session.hasFailed) }

    /// Set by the bar. Called before each picture is used, because nobody may have told that it is not on the screen any more.
    @ObservationIgnored var lookAtBar: () -> Void = {}
    /// Set by the bar, which moves off the points that the next step needs. Without points it goes back.
    @ObservationIgnored var makeWay: (_ points: [ScreenPoint], _ display: Int) -> Bool = { _, _ in false }
    /// Called before each picture is used, to find out about a lock that nobody told of.
    @ObservationIgnored public var onPicture: () -> Void = {}

    /// The screen was locked or fell asleep, or is back.
    /// - Parameter why: only if the person can do something about it.
    public func screen(isAway: Bool, why: String? = nil) {
        (self.isAway, awayWhy) = (isAway, why)
        session.screen(isAway: isAway, why: why)
    }

    /// Whether the bar, or its strip while it is minimised, is on the screen now.
    public func bar(isShown: Bool) {
        isBarShown = isShown
        if live != nil { session.sendingIsShown(isShown) }
    }

    /// Even a minimised bar has to say that the screen is sent.
    public var needsStrip: Bool { live != nil && session.isCapturing && session.linkState != .none }

    public func useShortcut() {
        problem = onShortcut(settings.shortcut) ? nil : "Another app already uses \(settings.shortcut.words). Choose another shortcut."
    }

    // MARK: The server

    /// Where requests go while the real computer is used. Nothing if they go nowhere.
    public var server: ServerPlace? { canConnect ? (try? settings.destination.place()) ?? nil : nil }

    /// Whether requests go to the hosted Maximus.
    public var isHosted: Bool { account != nil && settings.destination == .semafore }
    /// Whether requests go to the person's own app at Semafore.
    public var isOwnApp: Bool { ownApp != nil && settings.destination == .ownApp }
    /// The sign-in service takes its place, so it is not offered beside it. Who has a key can go on, or remove it.
    public var offersOwnApp: Bool { ownApp != nil && (account == nil || settings.destination == .ownApp || ownApp?.about != nil || ownApp?.former.isEmpty == false) }
    private var entry: (any ServerEntry)? { isHosted ? account?.entry : isOwnApp ? ownApp?.entry : nil }
    public var usesServer: Bool { entry != nil || server != nil }
    /// How the bar and Settings call the place that the screen goes to.
    public var serverName: String? { entry != nil ? settings.destination.name : server?.words }
    /// Something that the person should know in time, although all goes well.
    public var notice: String? { live != nil && isOwnApp ? ownApp?.notice : nil }

    /// Chooses anything that needs no address.
    public func choose(_ destination: Destination) {
        serverProblem = nil
        guard destination != settings.destination else { return }
        change { $0.destination = destination }
        rebuild()
    }

    /// Checks and saves the address and the token, and connects if the real computer is in use. Without a new token, the
    /// one that was saved for the same server stays.
    @discardableResult public func useServer(address: String, token: String) -> Bool {
        do {
            let place = try ServerPlace(address)
            if !token.isEmpty { try tokens.save(ServerToken(token), for: place) }
            serverProblem = nil
            change { $0.destination = .server(address: address.trimmingCharacters(in: .whitespacesAndNewlines)) }
            rebuild()
            return true
        } catch {
            serverProblem = Self.words(for: error)
            return false
        }
    }

    public func forgetToken() {
        guard let place = try? settings.destination.place() else { return }
        do {
            try tokens.save(nil, for: place)
            serverProblem = nil
            rebuild()
        } catch { serverProblem = Self.words(for: error) }
    }

    private func access() -> ServerAccess? {
        guard canConnect else { return nil }
        do {
            return try settings.destination.place().map { ServerAccess(place: $0, token: try tokens.token(for: $0)) }
        } catch {
            // Without its token it would only be turned away.
            serverProblem = Self.words(for: error)
            return nil
        }
    }

    private static func words(for error: any Error) -> String {
        switch error {
        case let problem as ServerPlace.Problem: problem.words
        case let problem as ServerToken.Unusable: problem.words
        case let problem as KeychainTokens.Refused: problem.words
        default: "The token could not be saved or read."
        }
    }

    /// Switches between the practice window and the real computer. Only a press in Settings calls this with true.
    public func useThisComputer(_ on: Bool) {
        problem = nil
        if on {
            guard liveObstacle == nil else {
                change { $0.useThisComputer = false }
                problem = liveObstacle
                return
            }
            do {
                var asked = given
                asked.useThisComputer = true
                let next = try makeLive(LiveWish(settings: asked, server: access(), hosted: entry))
                session.shutDown()
                demo?.server.halt()
                demo = nil
                live = next
                session = next.session
                session.onPicture = { [weak self] in
                    self?.onPicture()
                    self?.lookAtBar()
                }
                session.onAim = { [weak self] in self?.makeWay($0, $1) ?? false }
                // Whoever ends the pictures with the button of macOS wants the same as with Pause.
                session.onEnded = { [weak self] byPerson in byPerson ? self?.pauseScreen(true) : self?.stay() }
                session.pauseScreen(settings.screenPaused)
                session.screen(isAway: isAway, why: awayWhy)
                session.sendingIsShown(isBarShown)
                next.start()
                session.connect()
                if isOwnApp { ownApp?.remind() }
            } catch {
                problem = "Maximus could not start on this computer: \(error)"
                change { $0.useThisComputer = false }
                return
            }
        } else if live != nil || demo == nil {
            endLive()
            practise()
        }
        change { $0.useThisComputer = on }
    }

    private func endLive() {
        session.shutDown()
        live?.end()
        live = nil
        _ = makeWay([], 1)
    }

    private func practise() {
        let demo = Demo(clock: clock, answersForPerson: answersForPerson, settings: settings)
        self.demo = demo
        session = demo.session
    }

    public func quit() {
        session.shutDown()
        live?.end()
    }

    // MARK: The bar

    public func press(_ button: BarButton) {
        switch button {
        case .talk, .mute: session.toggleMicrophone()
        case .settings: onOpenSettings()
        case .review:
            isMinimised = false
            reviewRequests += 1
        case .resume: session.resume()
        case .retry: session.connect()
        case .restart: restart()
        case .stop: session.stop()
        }
    }

    /// A new core and a new connection. The new core remembers no action names, so nothing from the old session may
    /// reach it, not even the token that carries on a task.
    private func restart() {
        guard session.hasFailed else { return }
        guard live == nil else { return rebuild() }
        endLive()
        practise()
    }

    /// Another server is another start. Nothing of the old session goes to it.
    private func rebuild() {
        guard live != nil else { return }
        endLive()
        practise()
        useThisComputer(true)
    }

    public func submitField() {
        let text = fieldText
        fieldText = ""
        session.submit(text)
    }

    /// Puts the words of a request that was not finished back into the field. The person sends them, because some of it may
    /// have been done already.
    public func askAgain() {
        guard fieldText.isEmpty, let words = session.unfinished else { return }
        session.clearUnfinished()
        fieldText = words
        fieldRequests += 1
    }

    /// The shortcut: opens the bar ready to type, or minimises it. A task keeps going either way.
    public func toggleBar() {
        isMinimised.toggle()
        guard !isMinimised else { return }
        fieldRequests += 1
        session.getReady()
    }

    /// Command and D.
    public func switchVoiceAndTyping() {
        session.toggleMicrophone()
        guard session.microphone != .on else { return }
        isMinimised = false
        fieldRequests += 1
        session.getReady()
    }

    public func escape() {
        if session.bar != .idle, session.bar != .offline, session.bar != .failed {
            stopHint = true
            clock.at(clock.nowMs + 1000) { [weak self] in self?.stopHint = false }
        }
        session.escape()
        if session.bar == .idle { stopHint = false }
    }
}
