import Accessibility
import AppKit
import MaximusKit
import MaximusLink
import MaximusSignIn
import Observation

/// The real screen, microphone and input, joined to the Rust core. Tests hand in a made-up one.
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

/// What the person chose, for a new start.
public struct LiveWish: Sendable {
    public let settings: AppSettings
    /// Nothing if no server is chosen, or if this build has no connection to one.
    public let server: ServerAccess?
    /// In place of `server` where each connection wants a new grant: at the hosted Maximus, and at the server in this app.
    public var hosted: (any ServerEntry)? = nil
    /// Who turns speech into text. No sound may go to the server where `keepsSound` says so.
    public var heardHere = HeardHere.never
}

extension LiveWish {
    fileprivate func hearing(_ here: HeardHere) -> LiveWish {
        var next = self
        next.heardHere = here
        return next
    }
}

/// What the bar, the windows and the menu share.
@MainActor @Observable public final class AppModel {
    public private(set) var settings: AppSettings
    public private(set) var live: LiveComputer
    public private(set) var session: Session
    public var isMinimised = false { didSet { tellCard() } }
    public var fieldText = "" {
        didSet {
            if oldValue.isEmpty, !fieldText.isEmpty {
                session.getReady()
                questionBefore = session.isRead ? session.approval : nil
            }
            if oldValue != fieldText {
                session.personTyped()
                session.draft(isEmpty: fieldText.isEmpty)
            }
        }
    }
    /// The question that could be read when the person began to type.
    @ObservationIgnored private var questionBefore: Approval?
    /// When Return was pressed for another question than the one that shows. The next press may belong to it.
    @ObservationIgnored private var missedAt: UInt64?
    /// Goes up when the field should take the keyboard.
    public private(set) var fieldRequests = 0
    /// Goes up when the approval card should take the keyboard.
    public private(set) var reviewRequests = 0
    public private(set) var problem: String?
    /// Why the last request was not sent, or could not do much, until that is put right.
    public private(set) var missing: Missing?
    /// The person put the note about Accessibility away.
    @ObservationIgnored private var knowsHandsAreMissing = false
    @ObservationIgnored private var knowsOfPause = false
    public private(set) var stopHint = false

    @ObservationIgnored public let permissions: any PermissionAsking
    /// Whether macOS allowed it at some time. Setup remembers that.
    @ObservationIgnored public var wasAllowed: (Permission) -> Bool = { _ in false }
    /// Opens the page of setup that explains it and leads to the switch.
    @ObservationIgnored public var onOpenPermission: (Permission) -> Void = { _ in }
    @ObservationIgnored public var onOpenSettings: () -> Void = {}
    /// Registers a new shortcut, and says whether macOS gave it to Maximus.
    @ObservationIgnored public var onShortcut: (Shortcut) -> Bool = { _ in true }
    @ObservationIgnored private let store: any SettingsStoring
    @ObservationIgnored private let clock: any SessionClock
    @ObservationIgnored private let makeLive: (LiveWish) -> LiveComputer
    /// Whether this build can connect to a server at all.
    @ObservationIgnored public let canConnect: Bool
    /// What this copy is made of. The app says it once at its start. Until then, only whether it has the client.
    public var build: BuildRevisions
    /// Every revision that is in play, for the About section of the settings.
    public var about: About { About(build: build, server: session.serverRevisions) }
    @ObservationIgnored private let tokens: any TokenStoring
    /// The sign-in at the hosted Maximus. Nothing if this build has none to offer.
    @ObservationIgnored public let account: Account?
    /// The server in this app. Nothing if this build has none.
    @ObservationIgnored public let local: (any LocalServing)?
    /// What speech needs on this Mac, for setup and Settings together. Nothing if this build cannot load it.
    @ObservationIgnored public let hearing: (any HearingFilesLoading)?
    /// Who turns speech into text in the present session, and so what leaves this Mac. Setup and Settings say it. It follows
    /// the download as soon as nothing is going on, because one connection never gets both sound and words.
    public private(set) var heardHere: HeardHere
    /// What is wrong with the address or the token.
    public private(set) var serverProblem: String?
    /// Every new session has to know these three before it connects.
    @ObservationIgnored private var isAway: Bool
    @ObservationIgnored private var awayWhy: String?
    @ObservationIgnored private var isBarShown: Bool
    /// What macOS allowed at the last look.
    public private(set) var allowed: Set<Permission> = []

    /// - Parameters:
    ///   - isAway: nobody can see the screen at the start, because it is locked or asleep.
    ///   - waitsForBar: no picture is sent before a bar is there to say so. Only without one does a test turn this off.
    public init(
        store: any SettingsStoring, permissions: any PermissionAsking, clock: any SessionClock, canConnect: Bool = false,
        tokens: any TokenStoring = MemoryTokens(), account: Account? = nil, local: (any LocalServing)? = nil,
        hearing: (any HearingFilesLoading)? = nil, isAway: Bool = false, waitsForBar: Bool = true,
        makeLive: @escaping (LiveWish) -> LiveComputer
    ) {
        let settings = store.load()
        // Without a connection there is nothing to sign in for.
        let account = canConnect ? account : nil
        let choice = ChosenServer(settings.destination, canConnect: canConnect, account: account, local: local)
        let (wish, problem) = choice.wish(settings, canSee: permissions.state(.screen) == .allowed, tokens)
        self.store = store
        self.permissions = permissions
        self.clock = clock
        self.canConnect = canConnect
        build = BuildRevisions(version: nil, commit: nil, core: nil, client: canConnect ? .built(protocolVersion: nil, revision: nil) : .none)
        self.tokens = tokens
        self.account = account
        self.local = local
        self.hearing = hearing
        self.makeLive = makeLive
        self.settings = settings
        self.isAway = isAway
        isBarShown = !waitsForBar
        serverProblem = problem
        let here = HeardHere(hearing?.state, staysHere: settings.soundStaysHere)
        let live = makeLive(wish.hearing(here))
        (self.live, session, heardHere) = (live, live.session, here)
        self.account?.onChange = { [weak self] in if self?.isHosted == true { self?.rebuild() } }
        runLocal()
        begin()
        followHearing()
        // Whoever used only the made-up window of an older version has none yet.
        if settings.finishedSetup, !usesServer { missing = canConnect ? .server : .connection }
    }

    // MARK: Settings

    public func change(_ change: (inout AppSettings) -> Void) {
        var next = settings
        change(&next)
        guard next != settings else { return }
        let old = settings
        settings = next
        // First of all, so that nothing more is read from it.
        if old.hiddenApps != next.hiddenApps { live.hide(Set(next.hiddenApps)) }
        store.save(next)
        session.apply(given)
        stay()
        if old.microphoneOn != next.microphoneOn || old.finishedSetup != next.finishedSetup { listen() }
        if old.shortcut != next.shortcut { useShortcut() }
    }

    /// What counts now. Without a server nobody could see anything, so there is no live view.
    private var given: AppSettings { choice.given(settings, canSee: canSee) }
    private var canSee: Bool { permissions.state(.screen) == .allowed }

    // MARK: The screen

    /// The person's own pause, which stays when the app starts again. Also ends one that Maximus made because the screen could
    /// not be read.
    public func pauseScreen(_ on: Bool) {
        change { $0.screenPaused = on }
        session.pauseScreen(on)
        knowsOfPause = false
        if !on, missing == .paused { missing = nil }
        stay()
    }

    /// In Settings, where the choice has the same plain words as in setup.
    public func chooseLive(_ on: Bool) { change { ($0.liveScreen, $0.askedLiveScreen) = (on, true) } }

    private func stay() { live.stay(given.isLive && !session.isPaused && !session.hasFailed) }

    /// Set by the bar. Called before each picture is used, because nobody may have told that it is not on the screen any more.
    @ObservationIgnored var lookAtBar: () -> Void = {}
    /// Reads it aloud, for a person who uses VoiceOver.
    @ObservationIgnored var announce: (String) -> Void = { AccessibilityNotification.Announcement($0).post() }
    /// What the app handles right now. Tests hand in their own.
    @ObservationIgnored var currentEvent: () -> NSEvent? = { NSApp?.currentEvent }
    /// Set by the bar, which moves off the points that the next step needs. Without points it goes back.
    @ObservationIgnored var makeWay: (_ points: [ScreenPoint], _ display: Int) -> Bool = { _, _ in false }
    /// Set by the bar, which leaves the field that Maximus types into free as far as it can.
    @ObservationIgnored var leaveField: (CGRect) -> Void = { _ in }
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
        session.sendingIsShown(isShown)
        tellCard()
    }

    /// Minimised, only the strip is left, which has no card.
    private func tellCard() { session.card(isSeen: isBarShown && !isMinimised) }

    /// Even a minimised bar has to say that the screen is sent, or that the microphone is on.
    public var needsStrip: Bool { session.isCapturing && session.linkState != .none || session.microphone == .on }

    // MARK: The microphone

    /// The person's own press, which counts from now on, also when the app starts again.
    public func toggleMicrophone() {
        let on = !session.isVoiceOn
        lookAtPermissions()
        if on, let missing = lack(forVoice: true) { return say(missing) }
        missing = nil
        if on { sayHandsAreMissing() }
        change { $0.microphoneOn = on }
        session.setMicrophone(on: on)
    }

    /// In Settings. It does not connect by itself, as a press on Talk does.
    public func chooseMicrophone(_ on: Bool) { change { $0.microphoneOn = on } }

    /// The person's own choice, in Settings. It holds until this Mac can turn speech into text again.
    public func sendSoundInstead() {
        if heardHere == .notNow { change { $0.soundStaysHere = false } }
    }

    private func listen() {
        guard settings.microphoneOn else { return session.setMicrophone(on: false) }
        // Without a server nobody would hear it, and one that sees nothing could not help.
        if settings.finishedSetup, lack(forVoice: true) == nil { session.listen() }
    }

    // MARK: What is missing

    private func lack(forVoice: Bool = false) -> Missing? {
        guard usesServer else { return canConnect ? .server : .connection }
        if isLocal, local?.state == .needsKey { return .key }
        let needed: [Permission] = forVoice ? [.screen, .microphone] : [.screen]
        if let permission = needed.first(where: { permissions.state($0) != .allowed }) {
            return .permission(permission, wasAllowed: wasAllowed(permission))
        }
        // The microphone may stay on during a pause.
        return session.isPaused && !forVoice ? .paused : nil
    }

    /// Without Accessibility, Maximus can still explain and point, so a request goes out. Said until the person puts it away.
    private func sayHandsAreMissing() {
        guard !knowsHandsAreMissing, let hands = handsLack() else { return }
        say(hands)
    }
    private func handsLack() -> Missing? {
        permissions.state(.accessibility) == .allowed ? nil : .permission(.accessibility, wasAllowed: wasAllowed(.accessibility))
    }
    private var saysHands: Bool { if case .permission(.accessibility, _) = missing { true } else { false } }

    /// What the note says now, after something was put right.
    private func lookAtMissing() {
        guard let missing else { return }
        if saysHands { self.missing = handsLack(); return }
        if case .permission(.microphone, _) = missing { self.missing = lack(forVoice: true) } else { self.missing = lack() }
    }

    private func say(_ missing: Missing) {
        session.clearProblem()
        self.missing = missing
    }
    public func clearMissing() {
        if saysHands { knowsHandsAreMissing = true }
        if missing == .paused { knowsOfPause = true }
        missing = nil
    }

    /// The button next to what is missing.
    public func fixMissing() {
        switch missing {
        case .permission(let permission, _): onOpenPermission(permission)
        case .server, .connection, .key: onOpenSettings()
        case .paused:
            let hasTyped = Session.isForServer(fieldText)
            pauseScreen(false)
            if hasTyped { submitField() } else { session.askToSayAgain() }
        case nil: break
        }
    }

    /// macOS tells nobody when the person allows something or takes it back, so this is called when they come back to
    /// Maximus, and all the time while setup is open. It only looks.
    public func lookAtPermissions() {
        let before = allowed
        allowed = Set(Permission.allCases.filter { permissions.state($0) == .allowed })
        guard allowed != before else { return }
        // What watches the person's own mouse and keyboard hears nothing if it began without the permission.
        if allowed.contains(.accessibility), !before.contains(.accessibility) {
            live.end()
            live.start()
        }
        session.apply(given)
        stay()
        if allowed.contains(.screen), !before.contains(.screen), session.isPaused, !settings.screenPaused { session.pauseScreen(false) }
        if allowed.contains(.accessibility) { knowsHandsAreMissing = false }
        lookAtMissing()
        if allowed.isSuperset(of: [.screen, .microphone]) { listen() } else { session.setMicrophone(on: false) }
    }

    public func useShortcut() {
        problem = onShortcut(settings.shortcut) ? nil : "Another app already uses \(settings.shortcut.words). Choose another shortcut."
    }

    // MARK: The server

    private var choice: ChosenServer { ChosenServer(settings.destination, canConnect: canConnect, account: account, local: local) }
    /// Where requests go. Nothing if they go nowhere.
    public var server: ServerPlace? { choice.server }

    /// Whether requests go to the hosted Maximus.
    public var isHosted: Bool { account != nil && settings.destination == .semafore }
    private var entry: (any ServerEntry)? { choice.entry }
    public var usesServer: Bool { choice.isOne }
    /// How the bar and Settings call the place that the screen goes to.
    public var serverName: String? { entry != nil ? settings.destination.name : server?.words }

    /// Chooses anything that needs no address.
    public func choose(_ destination: Destination) {
        serverProblem = nil
        guard destination != settings.destination else { return }
        change { $0.destination = destination }
        runLocal()
        rebuild()
    }

    /// Checks and saves the address and the token, and connects. Without a new token, the
    /// one that was saved for the same server stays.
    @discardableResult public func useServer(address: String, token: String) -> Bool {
        do {
            let place = try ServerPlace(address)
            if !token.isEmpty { try tokens.save(ServerToken(token), for: place) }
            serverProblem = nil
            change { $0.destination = .server(address: address.trimmingCharacters(in: .whitespacesAndNewlines)) }
            runLocal()
            rebuild()
            return true
        } catch {
            serverProblem = Self.words(for: error)
            return false
        }
    }

    // MARK: The server in this app

    /// Whether requests go to the server in this app.
    public var isLocal: Bool { local != nil && settings.destination == .thisMac }

    /// Only for those who use it. Otherwise nothing of it runs.
    private func runLocal() {
        local?.run(canConnect && isLocal ? LocalWish(model: settings.model, usdPerDay: settings.usdPerDay) : nil)
    }

    /// Checks the model and its key, saves both, and has the server in this app start with them.
    /// - Returns: what is wrong, in words for the person. Then nothing has changed.
    public func use(_ draft: ModelDraft) -> String? {
        guard let local else { return LocalState.noServerWords }
        do {
            let (model, key) = try draft.checked()
            guard key != nil || !model.isHosted || local.hasKey(for: model) else { return ModelDraft.noKey }
            if let key { try local.save(key, for: model) }
            serverProblem = nil
            // A key that was refused can have been put right at its service, so the same one counts as a new try.
            if model != settings.model || settings.destination != .thisMac || key != nil || local.state.hasFailed {
                change { ($0.model, $0.destination) = (model, .thisMac) }
                runLocal()
                rebuild()
            }
            return nil
        } catch let problem as ModelDraft.Unusable { return problem.words } catch { return error.localizedDescription }
    }

    /// - Returns: what is wrong, if it could not be removed.
    public func forgetKey(for model: ModelChoice) -> String? {
        do { try local?.save(nil, for: model) } catch { return error.localizedDescription }
        if isLocal { rebuild() }
        return nil
    }

    public func limit(usdPerDay: Double) {
        change { $0.usdPerDay = DailyLimit.usable(usdPerDay) }
        guard isLocal else { return }
        runLocal()
        rebuild()
    }

    public func forgetToken() {
        guard let place = try? settings.destination.place() else { return }
        do {
            try tokens.save(nil, for: place)
            serverProblem = nil
            rebuild()
        } catch { serverProblem = Self.words(for: error) }
    }

    static func words(for error: any Error) -> String {
        switch error {
        case let problem as ServerPlace.Problem: problem.words
        case let problem as ServerToken.Unusable: problem.words
        case let problem as KeychainTokens.Refused: problem.words
        default: "The token could not be saved or read."
        }
    }

    /// Joins the session to the windows, tells it how things stand, and connects.
    private func begin() {
        session.onPicture = { [weak self] in
            self?.onPicture()
            self?.lookAtBar()
        }
        session.onAim = { [weak self] in self?.makeWay($0, $1) ?? false }
        session.onField = { [weak self] in self?.leaveField($0) }
        session.onGivenBack = { [weak self] in self?.takeBack() }
        session.onSpokeInPause = { [weak self] in if let self, !knowsOfPause { say(.paused) } }
        session.onEnded = { [weak self] in self?.picturesEnded(byPerson: $0) }
        session.pauseScreen(settings.screenPaused)
        session.screen(isAway: isAway, why: awayWhy)
        session.sendingIsShown(isBarShown)
        tellCard()
        allowed = Set(Permission.allCases.filter { permissions.state($0) == .allowed })
        live.start()
        listen()
        session.connect()
    }

    private func picturesEnded(byPerson: Bool) {
        // Whoever ends the pictures with the button of macOS wants the same as with Pause.
        if byPerson { return pauseScreen(true) }
        stay()
        if let missing = lack(), case .permission = missing { say(missing) }
    }

    /// Another server, and a core that failed, mean another start. Nothing of the old session goes to the new one: its core
    /// remembers no action names, so not even the token that carries on a task may reach it.
    private func rebuild() {
        session.shutDown()
        live.end()
        _ = makeWay([], 1)
        let (wish, problem) = choice.wish(settings, canSee: canSee, tokens)
        if let problem { serverProblem = problem }
        heardHere = hearsHere
        live = makeLive(wish.hearing(heardHere))
        session = live.session
        begin()
        lookAtMissing()
    }

    /// What the next session will do.
    private var hearsHere: HeardHere { HeardHere(hearing?.state, staysHere: settings.soundStaysHere) }

    /// The download is there, or cannot be used any more. If that takes another session, it comes once nothing is going on in this one.
    private func followHearing() {
        if hearing?.state == .ready, !settings.soundStaysHere {
            settings.soundStaysHere = true
            store.save(settings)
        }
        let (here, isSpare) = withObservationTracking {
            (hearsHere, session.isSpare)
        } onChange: { [weak self] in
            Task { @MainActor in self?.followHearing() }
        }
        guard here != heardHere else { return }
        guard here != .notNow else {
            // At once, also in the middle of a task. The session can stay, because it does less than before and nothing else.
            heardHere = here
            return session.hearNobody()
        }
        if isSpare { rebuild() }
    }

    public func quit() {
        session.shutDown()
        live.end()
        local?.run(nil)
    }

    // MARK: The bar

    public func press(_ button: BarButton) {
        switch button {
        case .talk, .mute: toggleMicrophone()
        case .settings: onOpenSettings()
        case .review:
            isMinimised = false
            reviewRequests += 1
        case .resume: session.resume()
        case .retry:
            // What was wrong may have been put right somewhere else, such as an account without credit.
            if isLocal, local?.state.hasFailed == true { runLocal() }
            session.connect()
        case .restart: if session.hasFailed { rebuild() }
        case .stop: session.stop()
        }
    }

    /// A key that is still held down was meant for whatever was there before.
    var isKeyHeld: Bool { currentEvent().map { $0.type == .keyDown && $0.isARepeat } ?? false }

    /// Takes a yes from the card, but not from a key that is held down.
    func answer(_ approval: Approval, yes: Bool) {
        if !yes || !isKeyHeld { session.answer(approval, yes: yes, msAgo: eventAgeMs) }
    }

    /// How long the key or the button waited until the app got to it.
    private var eventAgeMs: UInt64 {
        guard let event = currentEvent(), event.timestamp > 0 else { return 0 }
        return UInt64(max(0, ProcessInfo.processInfo.systemUptime - event.timestamp) * 1000)
    }

    public func submitField() {
        let text = fieldText
        // "Stop" ends everything, not only the question.
        if let question = session.approval, Session.isForServer(text), answers(text, to: question) { return }
        // Return in the empty field.
        if text.isEmpty, let approval = session.approval { return answer(approval, yes: true) }
        lookAtPermissions()
        // Before anything leaves. The words stay in the field, so that they can be sent once it is put right.
        if Session.isForServer(text), let missing = lack() { return say(missing) }
        missing = nil
        if Session.isForServer(text) { sayHandsAreMissing() }
        fieldText = ""
        session.submit(text)
    }

    /// Typing "yes" is the same as the button on the card. True if nothing is left to send.
    private func answers(_ text: String, to question: Approval) -> Bool {
        let answer = ShortAnswer(text, to: question.summary)
        // For a yes, the card must also be there now, and not only when the person began to write.
        let isMeant = questionBefore == question && (answer != .yes || session.isRead)
        if case .no(goesOn: true) = answer {
            if isMeant { session.answerTyped(question, yes: false) }
            return false
        }
        guard answer != .other else { return false }
        // Begun before this question could be read, it stays in the field, and another Return counts.
        guard isMeant else {
            questionBefore = session.isRead ? question : nil
            missedAt = clock.nowMs
            return true
        }
        if answer == .yes, let missed = missedAt, clock.nowMs < missed + Session.settleMs + eventAgeMs {
            missedAt = clock.nowMs
            return true
        }
        missedAt = nil
        fieldText = ""
        session.answerTyped(question, yes: answer == .yes)
        return true
    }

    /// The connection, the screen and the microphone in whole sentences, below the bar's icons. The person opens it.
    public var showsDetails = false

    /// What the person had asked for, before a button here sent it again in other words, and what came of it until then.
    @ObservationIgnored private var sentFor: (sent: String, asked: String, before: Trail)?
    /// The steps of every try of the request that was not finished.
    private var tried: Trail { session.trail.following(sentFor.flatMap { $0.sent == session.unfinished ? $0.before : nil } ?? Trail()) }

    /// What a request that was not finished came to, and what can be done about it now.
    public var notFinished: NotFinished? {
        guard let words = session.unfinished else { return nil }
        let canSend = usesServer && session.linkState.isReady && !session.hasFailed && lack() == nil
        return NotFinished(asked: sentFor?.sent == words ? sentFor?.asked ?? words : words, reply: session.reply, after: session.trail, canSend: canSend)
    }

    /// A button below a request that was not finished. Each sends a request that follows from it at once, where one can be sent.
    public func take(_ next: NextTry) {
        guard let unfinished = notFinished, unfinished.offers.contains(next) else { return }
        // Nothing would reach the server, so the words wait in the field for the person.
        guard unfinished.canSend, let request = next.request(for: unfinished.asked, after: tried) else { return askAgain() }
        lookAtPermissions()
        if let missing = lack() { return say(missing) }
        missing = nil
        // To point, Maximus needs no hands.
        if next != .showMe { sayHandsAreMissing() }
        sentFor = (request, unfinished.asked, tried)
        session.submit(request)
    }

    /// Puts the words for what is left of a request back into the field, for the person to send.
    public func askAgain() {
        guard fieldText.isEmpty, let asked = notFinished?.asked, let words = NextTry.again.request(for: asked, after: tried) else { return }
        sentFor = (words, asked, tried)
        session.clearUnfinished()
        fieldText = words
        fieldRequests += 1
    }

    /// It got too late for a request that waited for the server. Whatever the person is writing stays, and then the bar has the
    /// old words with a button.
    private func takeBack() {
        guard fieldText.isEmpty, let words = session.unfinished else { return }
        session.clearUnfinished()
        fieldText = words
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
        toggleMicrophone()
        guard session.microphone != .on else { return }
        isMinimised = false
        fieldRequests += 1
        session.getReady()
    }

    /// - Parameter isInBar: the bar has the keyboard, and Escape there also says no to its question.
    public func escape(isInBar: Bool = false) {
        let question = isInBar && fieldText.isEmpty ? session.approval : nil
        defer { if let question { session.answer(question, yes: false) } }
        if session.bar != .idle, session.bar != .offline, session.bar != .failed {
            stopHint = true
            clock.at(clock.nowMs + 1000) { [weak self] in self?.stopHint = false }
        }
        session.escape()
        if session.bar == .idle { stopHint = false }
    }
}
