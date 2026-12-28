import AppKit
import MaximusHearing
import MaximusKit
import MaximusLink
import MaximusServer
import MaximusSetup
import MaximusSignIn
import MaximusSystem
import MaximusUI
import MaximusUpdate
#if HAS_CLIENT
    import MaximusSemafore
#endif
import SwiftUI

@MainActor final class AppDelegate: NSObject, NSApplicationDelegate {
    private let model: AppModel
    private let keyboard: KeyboardKeeper
    private var bar: BarWindow?
    private var overlay: ScreenOverlay?
    private var windows: [String: NSWindow] = [:]
    private var hotKey: HotKey?
    private var status: StatusItem?
    private var escapeMonitor: Any?
    private var hadApproval = false
    private var away: Away?
    private let download: HearingDownload
    private let hearing: HearingKeeper
    private lazy var updates = Updates(giveSignIns: Updates.giveSignIns) { [model] in model.doing }
    private lazy var setup: SetupWindow = .init(
        host: SetupConnection(
            model: model, updates: updates,
            showSettings: { [weak self] in self?.openSettings() }))

    override init() {
        let keyboard = KeyboardKeeper(front: .real())
        self.keyboard = keyboard
        Updates.takeSignIns()
        let (download, recogniser) = (HearingDownload(), LocalHearing())
        recogniser.onNotGenuine = { [weak download] in download?.replaceIfNotGenuine() }
        recogniser.onUnreadable = { [weak download] in download?.areUnreadable() }
        self.download = download
        let model = AppModel(
            store: SavedSettings(), permissions: SystemPermissions(), clock: SystemClock(), canConnect: Self.canConnect, tokens: KeychainTokens(),
            account: HostedService.shipped().map { Account(service: $0, keys: KeychainKeys(for: $0), page: SystemPage()) },
            local: LocalServer(), hearing: download, isAway: !Away.now.isEmpty
        ) { wish in
            let hosted = wish.hosted.flatMap { Self.link(through: $0, wish.settings) }
            let live = Live(
                settings: wish.settings, keyboard: keyboard.keyboard,
                server: hosted.map { ($0, wish.settings.destination.name) }
                    ?? wish.server.flatMap { server in Self.link(to: server).map { ($0, server.place.words) } },
                hearing: wish.heardHere == .everything ? recogniser : nil, heardHere: wish.heardHere)
            return LiveComputer(session: live.session, tryOut: live.tryOut, start: live.start, end: live.end, hide: live.hide, stay: { (hosted as? UseLink)?.stay(isLive: $0) })
        }
        self.model = model
        let info = Bundle.main.infoDictionary ?? [:]
        model.build = BuildRevisions(info: info, core: CoreRevision.said, client: Self.client(info))
        hearing = HearingKeeper(recogniser, files: download) { model.settings.finishedSetup && model.settings.microphoneOn }
        super.init()
    }

    #if HAS_CLIENT
        private static let canConnect = true
        private static func client(_ info: [String: Any]) -> BuildRevisions.Client {
            .built(protocolVersion: ServerConnection.clientProtocol, revision: BuildRevisions.clientRevision(in: info))
        }
        private static func link(to server: ServerAccess) -> (any ServerLink)? {
            ServerConnection.semafore(to: server.place, token: server.token, clock: SystemClock())
        }
        private static func link(through entry: any ServerEntry, _ settings: AppSettings) -> (any ServerLink)? {
            // The one in this app costs nothing while nobody uses it.
            guard !entry.isOnThisMac else { return ServerConnection.semafore(through: entry, clock: SystemClock()) }
            // Nothing is sent during a pause, so there is nothing to stay connected for.
            let staying = Staying(isLive: settings.isLive && !settings.screenPaused, quietMs: UInt64(max(0, settings.stayConnectedMs)))
            return UseLink(ServerConnection.semafore(through: entry, clock: SystemClock()), entry: entry, staying: staying, clock: SystemClock())
        }
    #else
        private static let canConnect = false
        private static func client(_ info: [String: Any]) -> BuildRevisions.Client { .none }
        private static func link(to server: ServerAccess) -> (any ServerLink)? { nil }
        private static func link(through entry: any ServerEntry, _ settings: AppSettings) -> (any ServerLink)? { nil }
    #endif

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = MainMenu.make(self)
        model.onOpenSettings = { [weak self] in self?.openSettings() }
        model.onOpenPermission = { [weak self] in self?.setup.open(for: $0) }
        model.wasAllowed = { [weak self] in self?.setup.wasAllowed($0) ?? false }
        let bar = BarWindow(model: model)
        self.bar = bar
        overlay = ScreenOverlay(model: model)
        escapeMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if event.keyCode == 53, OwnPanel.accepts(event), let self { model.escape(isInBar: event.window === self.bar?.panel) }
            return event
        }
        follow()

        status = StatusItem(model: model, delegate: self)
        let hotKey = HotKey { [weak self] in self?.model.toggleBar() }
        self.hotKey = hotKey
        model.onShortcut = { hotKey.use($0) }
        model.useShortcut()
        let reasons = Away.now
        model.screen(isAway: !reasons.isEmpty, why: Away.words(for: reasons))
        let away = Away(reasons: reasons) { [weak self] in self?.model.screen(isAway: $0, why: $1) }
        self.away = away
        model.onPicture = { [weak away] in away?.look() }
        download.goOn()
        hearing.follow()
        _ = setup.openIfNeeded()
        if model.settings.finishedSetup { updates.start() }
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        model.lookAtPermissions()
    }

    func applicationWillTerminate(_ notification: Notification) {
        model.quit()
        updates.quit()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    /// Shows, hides and places the bar as the model changes.
    private func follow() {
        withObservationTracking {
            let isAsking = model.session.approval != nil
            // A question brings the bar back, but never takes the keyboard from what the person is typing.
            if isAsking, !hadApproval, model.isMinimised { model.isMinimised = false }
            hadApproval = isAsking
            _ = (model.settings.corner, model.settings.textSize, model.session.reply, model.session.problem, model.missing, model.session.drawings.count)
            if model.isMinimised, !model.needsStrip { bar?.hide() } else { bar?.show(takingKeyboard: false) }
            _ = (model.fieldRequests, model.reviewRequests)
        } onChange: { [weak self] in
            Task { @MainActor in self?.follow() }
        }
        // Counted even while minimised, so an old request never takes the keyboard later.
        let requests = model.fieldRequests + model.reviewRequests
        if requests > keyboardRequests, !model.isMinimised { bar?.show(takingKeyboard: true) }
        keyboardRequests = requests
    }
    private var keyboardRequests = 0

    // MARK: Windows

    @objc func openSettings() {
        show("settings", "Maximus settings") { SettingsView(model: model) }
    }

    @objc func openSetup() { setup.open() }
    @objc func checkForUpdates() { updates.check() }
    @objc func openLicences() {
        if let file = Bundle.main.url(forResource: "Licences", withExtension: "txt") { NSWorkspace.shared.open(file) }
    }

    private func show(_ name: String, _ title: String, @ViewBuilder _ content: () -> some View) {
        let window =
            windows[name]
            ?? {
                let window = NSWindow(contentViewController: NSHostingController(rootView: content()))
                window.title = title
                window.styleMask = [.titled, .closable, .miniaturizable, .resizable]
                window.isReleasedWhenClosed = false
                window.isRestorable = false
                window.center()
                windows[name] = window
                return window
            }()
        NSApp.activate()
        window.makeKeyAndOrderFront(nil)
    }

    // MARK: Menu

    @objc func stopTask() { model.press(.stop) }
    @objc func switchVoice() { model.switchVoiceAndTyping() }
    @objc func review() { if model.session.approval != nil { model.press(.review) } }
    @objc func resume() { model.press(.resume) }
    @objc func pauseScreen() { model.pauseScreen(!model.session.isPaused) }
    @objc func toggleBar() { model.toggleBar() }
    @objc func retry() {
        switch model.session.bar {
        case .offline: model.press(.retry)
        case .failed: model.press(.restart)
        default: break
        }
    }
    @objc func clearDrawings() { model.session.clearDrawings() }
}
