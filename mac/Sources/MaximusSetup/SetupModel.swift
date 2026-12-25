import Foundation
import MaximusKit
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
    case later, mac, mine, semafore
    /// Only for those who have chosen it in Settings, where its key belongs. Setup keeps it.
    case ownApp
    var id: String { rawValue }
}

/// Setup without its windows. It looks at the permissions and never asks for one unless the person pressed the button.
@MainActor @Observable public final class SetupModel {
    private(set) var step: SetupStep
    private(set) var states: [Permission: PermissionState] = [:]
    private(set) var stopTry = Exercise.ready
    private(set) var firstTry = Exercise.ready
    private(set) var apps: [AppChoice] = []
    var choice = ServerChoice.later
    var address = ""
    /// Handed on when the person goes on, and forgotten here.
    var token = ""
    private(set) var serverProblem: String?
    /// Whether Maximus should see the screen all the time. Counts once the person went on from its page.
    var looksAlways = false
    /// What Settings said when the page last took it over. If it changes, the person chose there in the meantime.
    @ObservationIgnored private var shownView: [Bool]?
    /// Only the page about the view is open, for somebody who finished setup before there was one.
    private(set) var isQuestion = false
    /// Nothing if this copy cannot update itself.
    private(set) var looksForUpdates: Bool?
    let mustMove: Bool

    @ObservationIgnored let host: any SetupHost
    @ObservationIgnored let finder: any AppFinding
    /// Called once when a permission that was off is on.
    @ObservationIgnored var onAllowed: (Permission) -> Void = { _ in }
    @ObservationIgnored var onExercise: (SetupStep) -> Void = { _ in }
    @ObservationIgnored var onReopen: () -> Void = {}
    @ObservationIgnored var onFinish: () -> Void = {}
    @ObservationIgnored private let store: any ProgressStoring
    private var progress: SetupProgress
    /// What the practice window had counted when an exercise began.
    @ObservationIgnored private var before = (stops: 0, finished: 0)
    /// What the server page showed first. Only a change to it is saved.
    private var shownServer = Destination.notChosen

    init(host: any SetupHost, store: any ProgressStoring, apps finder: any AppFinding, place: InstallPlace) {
        self.host = host
        self.store = store
        self.finder = finder
        mustMove = place == .download
        let progress = store.load()
        self.progress = progress
        step = progress.step ?? .welcome
        looksForUpdates = host.looksForUpdates
        readServer()
        readView()
        listApps(hidesPasswordManagers: !host.settings.finishedSetup)
        look()
    }

    // MARK: Pages

    func go(to next: SetupStep) {
        leave()
        isQuestion = false
        step = next
        if next == .hiddenApps { listApps(hidesPasswordManagers: true) }
        if next == .data { looksForUpdates = host.looksForUpdates }
        if next == .firstTask || next == .stop { countFromNow() }
        remember { $0.step = next }
        look()
    }

    /// However the person leaves a page, by a button, the list at the side or closing the window. A server that was not
    /// confirmed with Continue is not used: half an address is often one too, and the token would go there.
    private func leave() {
        guard stopTry == .running else { return }
        host.practice?.halt()
        stopTry = .ready
    }

    func goBack() { if let last = step.moved(by: -1) { go(to: last) } }

    /// Always possible, except with an address that cannot be used. No permission is ever needed to go on.
    func goOn() {
        if step == .server, !saveServer() { return }
        if step == .view { saveView() }
        if isQuestion {
            isQuestion = false
            step = .welcome
            return onFinish()
        }
        guard let next = step.moved(by: 1) else { return finish() }
        go(to: next)
    }

    /// The window was closed. Unfinished setup goes on at the same page the next time.
    func closed() {
        leave()
        readServer()
        // Asked once. Without an answer, everything stays as it was.
        if isQuestion { host.change { $0.askedLiveScreen = true } }
        isQuestion = false
        if host.settings.finishedSetup { remember { $0.step = nil } }
    }

    private func finish() {
        host.change { $0.finishedSetup = true }
        remember { $0.step = nil }
        step = .welcome
        onFinish()
        host.finished()
    }

    /// Somebody who used Maximus before there was a live view is asked, once.
    var hasQuestion: Bool { host.settings.finishedSetup && !host.settings.askedLiveScreen }

    /// Opens only that page. It is not remembered, because setup itself was finished long ago.
    func askAboutView() {
        guard hasQuestion else { return }
        leave()
        step = .view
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
        for permission in Permission.allCases {
            let state = host.permissions.state(permission)
            guard states[permission] != state else { continue }
            let wasOff = states[permission] != nil
            states[permission] = state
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
        followPractice()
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
        host.permissions.ask(permission)
    }

    func reopen() {
        leave()
        remember { $0.step = step }
        onReopen()
    }

    /// A permission that Maximus had and needs, and that is gone. Each loss is given once.
    func lost() -> Permission? {
        look()
        guard host.settings.useThisComputer else { return nil }
        let gone = Permission.allCases.first {
            states[$0] != .allowed && progress.allowed.contains($0) && !progress.told.contains($0)
        }
        if let gone { remember { $0.told.insert(gone) } }
        return gone
    }

    // MARK: Practice

    var canPractise: Bool { host.practice != nil }

    /// Opens the practice window and starts something to stop.
    func tryStop() { if start() { stopTry = .running } }
    func playFirstTask() { if start() { firstTry = .running } }

    private func start() -> Bool {
        guard let practice = host.practice else { return false }
        host.openPractice()
        practice.play()
        countFromNow()
        return true
    }

    private func countFromNow() { before = (host.practice?.stops ?? 0, host.practice?.finishedTasks ?? 0) }

    private func followPractice() {
        guard let practice = host.practice else { return }
        if stopTry == .running {
            // Another story in the practice window stops this one too, but then that one plays.
            if practice.stops > before.stops, !practice.isPlaying { end(\.stopTry, .done, .stop) }
            else if practice.finishedTasks > before.finished { end(\.stopTry, .missed, .stop) }
            else if !practice.isPlaying { stopTry = .ready }
        }
        guard step == .firstTask, firstTry != .done else { return }
        if practice.finishedTasks > before.finished {
            end(\.firstTry, .done, .firstTask)
        } else {
            firstTry = practice.isPlaying ? .running : .ready
        }
    }

    private func end(_ exercise: ReferenceWritableKeyPath<SetupModel, Exercise>, _ result: Exercise, _ step: SetupStep) {
        self[keyPath: exercise] = result
        onExercise(step)
    }

    // MARK: The server

    private func readServer() {
        shownServer = savedServer
        token = ""
        serverProblem = nil
        switch shownServer {
        case .notChosen: choice = .later
        case .thisMac: choice = .mac
        case .semafore: choice = .semafore
        case .ownApp: choice = .ownApp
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
            case .ownApp: host.settings.destination == .ownApp
            case .later, .mac, .mine: true
            }
        }
    }

    private var chosenServer: Destination {
        switch choice {
        case .later: .notChosen
        case .mac: .thisMac
        case .semafore: .semafore
        case .ownApp: .ownApp
        case .mine: .server(address: address.trimmingCharacters(in: .whitespacesAndNewlines))
        }
    }

    /// Whether the page holds something that does not count yet.
    var hasServerEdits: Bool { chosenServer != shownServer || choice == .mine && !token.isEmpty }

    private func saveServer() -> Bool {
        // After a mistake that was put right, the app has to hear of it too.
        guard hasServerEdits || serverProblem != nil else { return true }
        let wanted = chosenServer
        guard wanted != .server(address: "") else {
            serverProblem = "Enter the address of your server, or choose “Decide later”."
            return false
        }
        serverProblem = host.useServer(wanted, token: choice == .mine ? token : "")
        guard serverProblem == nil else { return false }
        readServer()
        return true
    }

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

    /// Counts at once, as in Settings.
    func hide(_ id: String, _ isHidden: Bool) {
        apps = apps.map { $0.id == id ? AppChoice(id: $0.id, name: $0.name, isHidden: isHidden) : $0 }
        save([id], isHidden: isHidden)
    }

    func add(_ app: FoundApp) {
        if !apps.contains(where: { $0.id == app.id }) { apps += [AppChoice(id: app.id, name: app.name, isHidden: true)] }
        hide(app.id, true)
    }

    private func save(_ ids: [String], isHidden: Bool) {
        guard !ids.isEmpty else { return }
        host.change { $0.hiddenApps = $0.hiddenApps.filter { !ids.contains($0) } + (isHidden ? ids : []) }
    }
}
