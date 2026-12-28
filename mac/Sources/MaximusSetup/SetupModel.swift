import Foundation
import MaximusKit
import MaximusLink
import Observation

/// What to tell the person about a permission.
enum Advice: Equatable {
    case allowed
    case ask
    /// macOS has asked once. After that, only a switch in System Settings helps.
    case turnOn
    /// The same, but macOS tells the app only after it was opened again.
    case turnOnAndReopen
    case refused
    case takenBack
}

enum ServerChoice: String, CaseIterable, Identifiable {
    /// Only in a copy that has an address to sign in at.
    case semafore
    case mac, mine
    case later
    var id: String { rawValue }
}

/// Setup without its windows. It looks at the permissions and never asks for one unless the person pressed the button.
@MainActor @Observable public final class SetupModel {
    private(set) var step: SetupStep
    private(set) var states: [Permission: PermissionState] = [:]
    private(set) var apps: [AppChoice] = []
    var choice = ServerChoice.later
    var address = ""
    /// Handed on when the person goes on, and forgotten here.
    var token = ""
    /// The model for the server in this app, and its key.
    var draft: ModelDraft
    private(set) var serverProblem: String?
    /// Whether Maximus should see the screen all the time. Counts once the person went on from its page.
    var looksAlways = false
    /// What Settings said when the page last took it over. If it changes, the person chose there in the meantime.
    @ObservationIgnored private var shownView: [Bool]?
    /// Only the question about the view is open, for somebody who finished setup without an answer to it.
    private(set) var isQuestion = false
    /// The step that is only drawn, at the page about clicking. It needs a press.
    private(set) var hasShownClick = false
    /// Nothing if this copy cannot update itself.
    private(set) var looksForUpdates: Bool?
    let mustMove: Bool

    @ObservationIgnored let host: any SetupHost
    @ObservationIgnored let finder: any AppFinding
    /// Called once when a permission that was off is on.
    @ObservationIgnored var onAllowed: (Permission) -> Void = { _ in }
    @ObservationIgnored var onReopen: () -> Void = {}
    @ObservationIgnored var onFinish: () -> Void = {}
    @ObservationIgnored private let store: any ProgressStoring
    private var progress: SetupProgress
    /// What the server page showed first. Only a change to it is saved.
    private var shownServer = Destination.notChosen

    init(host: any SetupHost, store: any ProgressStoring, apps finder: any AppFinding, place: InstallPlace) {
        self.host = host
        self.store = store
        self.finder = finder
        mustMove = place == .download
        let progress = store.load()
        self.progress = progress
        step = progress.step ?? .connect
        looksForUpdates = host.looksForUpdates
        draft = ModelDraft(host.settings.model)
        readServer()
        readView()
        listApps(hidesPasswordManagers: !host.settings.finishedSetup)
        look()
    }

    // MARK: Pages

    func go(to next: SetupStep) {
        isQuestion = false
        step = next
        hasShownClick = false
        // The page names what is hidden. After setup, nothing more is hidden behind the person's back.
        if next == .screen { listApps(hidesPasswordManagers: !host.settings.finishedSetup) }
        if next == .connect { looksForUpdates = host.looksForUpdates }
        remember { $0.step = next }
        look()
    }

    func goBack() { if let last = step.moved(by: -1) { go(to: last) } }

    /// Always possible, except with an address that cannot be used. No permission is ever needed to go on.
    func goOn() {
        if isQuestion {
            saveView()
            isQuestion = false
            step = .connect
            return onFinish()
        }
        if step == .connect, !saveServer() { return }
        // Going on is an answer only if the choice was on the page.
        if showsViewChoice { saveView() }
        guard let next = step.moved(by: 1) else { return finish() }
        go(to: next)
    }

    /// The window was closed. Unfinished setup goes on at the same page the next time.
    func closed() {
        // A server that was not confirmed with Continue is not used: half an address is often one too, and the token would go
        // there.
        readServer()
        // Asked once. Without an answer, everything stays as it was.
        if isQuestion { host.change { $0.askedLiveScreen = true } }
        isQuestion = false
        if host.settings.finishedSetup { remember { $0.step = nil } }
    }

    private func finish() {
        host.change { $0.finishedSetup = true }
        remember { $0.step = nil }
        step = .connect
        onFinish()
        host.finished()
    }

    /// When Maximus may look is asked where the screen is allowed, and not before: without the permission there is nothing to choose.
    var showsViewChoice: Bool { !isQuestion && step == .screen && states[.screen] == .allowed }

    /// The step that is drawn inside the window. Nothing on the Mac is touched.
    func showClick() { hasShownClick = true }

    /// Somebody who finished setup without an answer about the live view is asked, once.
    var hasQuestion: Bool { host.settings.finishedSetup && !host.settings.askedLiveScreen }

    /// Opens only that page. It is not remembered, because setup itself was finished long ago.
    func askAboutView() {
        guard hasQuestion else { return }
        step = .screen
        isQuestion = true
    }

    private func saveView() {
        readView()
        host.change { ($0.liveScreen, $0.askedLiveScreen) = (looksAlways, true) }
        readView()
    }

    /// What the person ticked here stays, unless they chose in Settings after that.
    private func readView() {
        let settings = host.settings, saved = [settings.askedLiveScreen, settings.liveScreen]
        guard shownView != saved else { return }
        shownView = saved
        // Whoever knows Maximus without it keeps what they have, unless they say otherwise.
        looksAlways = settings.askedLiveScreen ? settings.liveScreen : !settings.finishedSetup
    }

    var isUnfinished: Bool { !host.settings.finishedSetup || progress.step != nil }

    private func remember(_ change: (inout SetupProgress) -> Void) {
        var next = progress
        change(&next)
        guard next != progress else { return }
        progress = next
        store.save(next)
    }

    // MARK: Permissions

    /// Called every second while the window is open. It only looks.
    func look() {
        var hasChanged = false
        for permission in Permission.allCases {
            let state = host.permissions.state(permission)
            guard states[permission] != state else { continue }
            let wasOff = states[permission] != nil
            (states[permission], hasChanged) = (state, true)
            if state == .allowed {
                remember {
                    $0.allowed.insert(permission)
                    $0.told.remove(permission)
                }
                if wasOff { onAllowed(permission) }
            }
        }
        // Settings can have changed it in the meantime.
        if !hasServerEdits, shownServer != savedServer { readServer() }
        readView()
        if hasChanged { host.permissionsChanged() }
    }

    func advice(for permission: Permission) -> Advice {
        switch states[permission] ?? .notYet {
        case .allowed: return .allowed
        case .refused: return progress.allowed.contains(permission) ? .takenBack : .refused
        case .notYet:
            // Its list in System Settings only has apps that got an answer, and asking again does no harm.
            if permission == .microphone { return .ask }
            if progress.allowed.contains(permission) { return .takenBack }
            guard progress.asked.contains(permission) else { return .ask }
            return permission == .screen ? .turnOnAndReopen : .turnOn
        }
    }

    func ask(_ permission: Permission) {
        remember { $0.asked.insert(permission) }
        host.permissions.askAndOpenSettings(permission)
    }

    func reopen() {
        remember { $0.step = step }
        onReopen()
    }

    /// A permission that Maximus had and needs, and that is gone. Each loss is given once.
    func lost() -> Permission? {
        look()
        let gone = Permission.allCases.first {
            states[$0] != .allowed && progress.allowed.contains($0) && !progress.told.contains($0)
        }
        if let gone { remember { $0.told.insert(gone) } }
        return gone
    }

    // MARK: Speech

    /// What to say about the download that speech needs. First comes the microphone: whoever does not allow it has no use for
    /// this. But what already loads can always be paused.
    var hearing: HearingWords? {
        guard let state = host.hearing?.state else { return nil }
        switch state {
        case .loading, .checking: return HearingWords(state, here: host.heardHere)
        case .impossible, .missing, .ready, .failed: return states[.microphone] == .allowed ? HearingWords(state, here: host.heardHere) : nil
        }
    }

    /// Later. It loads nothing, and the offer stays here and in Settings.
    func leaveHearing() {
        // Somebody pressed Download before it failed. Without this, it would go on at the next start.
        if case .failed = host.hearing?.state { host.hearing?.pause() }
        goOn()
    }

    /// Whether the first request can be spoken. The server listens, if it can, unless this Mac does.
    var canSpeak: Bool { states[.microphone] == .allowed && host.settings.microphoneOn && host.heardHere != .notNow }

    // MARK: The server

    private func readServer() {
        shownServer = savedServer
        token = ""
        draft = ModelDraft(host.settings.model)
        serverProblem = nil
        switch shownServer {
        // The way that most people want. It counts only once they press Continue.
        case .notChosen: choice = host.local != nil && host.canConnect && !host.settings.finishedSetup ? .mac : .later
        case .thisMac: choice = .mac
        case .semafore: choice = .semafore
        case .server(let saved): (choice, address) = (.mine, saved)
        }
    }

    /// A choice that this copy does not offer counts as none.
    private var savedServer: Destination {
        let saved = host.settings.destination
        return saved == .semafore && host.account == nil ? .notChosen : saved
    }
    var serverChoices: [ServerChoice] {
        ServerChoice.allCases.filter { choice in
            switch choice {
            case .semafore: host.account != nil
            case .later, .mac, .mine: true
            }
        }
    }

    private var chosenServer: Destination {
        switch choice {
        case .later: .notChosen
        case .mac: .thisMac
        case .semafore: .semafore
        case .mine: .server(address: address.trimmingCharacters(in: .whitespacesAndNewlines))
        }
    }

    /// Whether the page holds something that does not count yet.
    var hasServerEdits: Bool { chosenServer != shownServer || choice == .mine && !token.isEmpty || choice == .mac && hasModelEdits }
    private var hasModelEdits: Bool { host.local != nil && draft != ModelDraft(host.settings.model) }

    private func saveServer() -> Bool {
        // After a mistake that was put right, the app has to hear of it too.
        guard hasServerEdits || serverProblem != nil else { return true }
        let wanted = chosenServer
        guard wanted != .server(address: "") else {
            serverProblem = "Enter the address of your server, or choose “Decide later”."
            return false
        }
        if wanted == .thisMac, host.local != nil {
            serverProblem = host.use(draft)
            guard serverProblem == nil else { return false }
            readServer()
            return true
        }
        serverProblem = host.useServer(wanted, token: choice == .mine ? token : "")
        guard serverProblem == nil else { return false }
        readServer()
        return true
    }

    // MARK: What is sent

    /// What the server said counts only for the server in use, and not for one that is being chosen on the page.
    private var passedOn: PassedOn {
        if choice == .mac, host.local != nil { return .model(draft.choice) }
        let isInUse = !hasServerEdits && shownServer != .notChosen && host.connection?.isReady == true
        return isInUse ? host.passedOn : .notSaid
    }

    var dataWords: DataWords {
        DataWords(passedOn: passedOn, here: host.heardHere, seesPasswordFields: states[.accessibility] == .allowed)
    }

    /// Under the choice to look all the time: everyone who gets the pictures, before the first one is sent.
    var alwaysWords: String { DataWords.always(to: host.settings.destination, passedOn: passedOn) }

    // MARK: Updates

    func lookForUpdates(_ on: Bool) {
        host.looksForUpdates = on
        looksForUpdates = host.looksForUpdates
    }

    // MARK: Hidden apps

    /// Reads the list anew. A password manager is hidden the first time it is found, and never again after the person decided.
    private func listApps(hidesPasswordManagers: Bool) {
        let found = SensitiveApps.all.compactMap { entry in finder.installed(entry.id).map { (app: $0, kind: entry.kind) } }
        if hidesPasswordManagers {
            let new = found.filter { $0.kind == .passwords && !progress.offered.contains($0.app.id) }.map(\.app.id)
            save(new, isHidden: true)
            remember { $0.offered.formUnion(found.map(\.app.id)) }
        }
        let hidden = host.settings.hiddenApps
        let others = hidden.filter { id in !found.contains { $0.app.id == id } }
        apps = found.map { AppChoice(id: $0.app.id, name: $0.app.name, isHidden: hidden.contains($0.app.id)) }
            + others.map { AppChoice(id: $0, name: finder.installed($0)?.name ?? $0, isHidden: true) }
    }

    /// The list itself is in Settings. The page about the screen says what is hidden already.
    var hiddenNames: [String] { apps.filter(\.isHidden).map(\.name) }

    private func save(_ ids: [String], isHidden: Bool) {
        guard !ids.isEmpty else { return }
        host.change { $0.hiddenApps = $0.hiddenApps.filter { !ids.contains($0) } + (isHidden ? ids : []) }
    }
}
