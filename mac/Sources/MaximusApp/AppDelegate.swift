import AppKit
import MaximusDemo
import MaximusKit
import MaximusLink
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
    private let options: Options
    private let model: AppModel
    private let keyboard: KeyboardKeeper
    private var bar: BarWindow?
    private var overlay: ScreenOverlay?
    private var windows: [String: NSWindow] = [:]
    private var hotKey: HotKey?
    private var status: StatusItem?
    private var escapeMonitor: Any?
    private var hadApproval = false
    private var snapshots: Snapshots?
    private var away: Away?
    /// Whether a demo run ever became the active app. It never should.
    private var tookKeyboard = false
    private lazy var updates = Updates { [model] in model.doing }
    private lazy var setup: SetupWindow = .init(
        host: SetupConnection(
            model: model, updates: updates,
            showPractice: { [weak self] in
                self?.openPractice()
                if let practice = self?.windows["practice"] { self?.setup.sit(beside: practice) }
            },
            showSettings: { [weak self] in self?.openSettings() }))

    init(options: Options) {
        self.options = options
        let isDemo = options.isDemoRun
        let keyboard = KeyboardKeeper()
        self.keyboard = keyboard
        if !isDemo { Updates.takeSignIns() }
        model = AppModel(
            store: isDemo ? MemorySettings() : SavedSettings(),
            permissions: isDemo ? FakePermissions() : SystemPermissions(), clock: SystemClock(),
            answersForPerson: options.autoplay,
            liveObstacle: isDemo ? "This is a demo run, so it only has the practice window." : nil,
            canConnect: Self.canConnect, tokens: isDemo ? MemoryTokens() : KeychainTokens(),
            account: isDemo ? nil : HostedService.shipped().map { Account(service: $0, keys: KeychainKeys(for: $0), page: SystemPage()) },
            ownApp: isDemo ? nil : OwnApp(keys: KeychainAppKeys(), former: SavedFormerKeys()), isAway: !isDemo && !Away.now.isEmpty
        ) { wish in
            let hosted = wish.hosted.flatMap { Self.link(through: $0, wish.settings) }
            let live = try Live(
                settings: wish.settings, keyboard: keyboard.keyboard,
                server: hosted.map { ($0, wish.settings.destination.name) }
                    ?? wish.server.flatMap { server in Self.link(to: server).map { ($0, server.place.words) } })
            return LiveComputer(session: live.session, tryOut: live.tryOut, start: live.start, end: live.end, hide: live.hide, stay: { hosted?.stay(isLive: $0) })
        }
        super.init()
    }

    #if HAS_CLIENT
        private static let canConnect = true
        private static func link(to server: ServerAccess) -> (any ServerLink)? {
            ServerConnection.semafore(to: server.place, token: server.token, clock: SystemClock())
        }
        private static func link(through entry: any ServerEntry, _ settings: AppSettings) -> UseLink? {
            // Nothing is sent during a pause, so there is nothing to stay connected for.
            let staying = Staying(isLive: settings.isLive && !settings.screenPaused, quietMs: UInt64(max(0, settings.stayConnectedMs)))
            return UseLink(ServerConnection.semafore(through: entry, clock: SystemClock()), entry: entry, staying: staying, clock: SystemClock())
        }
    #else
        private static let canConnect = false
        private static func link(to server: ServerAccess) -> (any ServerLink)? { nil }
        private static func link(through entry: any ServerEntry, _ settings: AppSettings) -> UseLink? { nil }
    #endif

    func applicationDidFinishLaunching(_ notification: Notification) {
        if options.renderOnly, let folder = options.snapshots {
            Snapshots(folder: folder).renderAll()
            SetupPictures.save(to: folder)
            return NSApp.terminate(nil)
        }
        NSApp.mainMenu = MainMenu.make(self)
        model.onOpenSettings = { [weak self] in self?.openSettings() }
        let bar = BarWindow(model: model)
        bar.panel.neverTakesKeyboard = options.isDemoRun
        self.bar = bar
        overlay = ScreenOverlay(model: model)
        escapeMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if event.keyCode == 53, OwnPanel.accepts(event) { self?.model.escape() }
            return event
        }
        follow()
        if options.isDemoRun { return playDemo() }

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
        if !setup.openIfNeeded() { openPractice() }
        if model.settings.finishedSetup { updates.start() }
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        guard options.isDemoRun else { return }
        tookKeyboard = true
        NSApp.deactivate()
    }

    func applicationWillTerminate(_ notification: Notification) {
        model.quit()
        if !options.isDemoRun { updates.quit() }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    /// Shows, hides and places the bar as the model changes.
    private func follow() {
        withObservationTracking {
            let isAsking = model.session.approval != nil
            // A question brings the bar back, but never takes the keyboard from what the person is typing.
            if isAsking, !hadApproval, model.isMinimised { model.isMinimised = false }
            hadApproval = isAsking
            _ = (model.settings.corner, model.settings.textSize, model.session.reply, model.session.problem, model.notice, model.session.drawings.count)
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

    @objc func openPractice() {
        show("practice", "Maximus practice window") { FollowingTextSize(model) { PracticeView(model: model) } }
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
                let kind = options.isDemoRun ? WatchOnlyWindow.self : NSWindow.self
                let window = kind.init(contentViewController: NSHostingController(rootView: content()))
                window.title = title
                window.styleMask = [.titled, .closable, .miniaturizable, .resizable]
                window.isReleasedWhenClosed = false
                window.center()
                windows[name] = window
                return window
            }()
        if options.isDemoRun { return window.orderFrontRegardless() }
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

    // MARK: Demo run

    private func playDemo() {
        openPractice()
        guard let practice = windows["practice"], let panel = bar?.panel, let demo = model.demo else { return }
        snapshots = options.snapshots.map { Snapshots(folder: $0) }
        snapshots?.watch(model: model, practice: practice, bar: panel)
        demo.server.playAll()
        Task { @MainActor in
            while demo.server.isPlaying { try? await Task.sleep(for: .milliseconds(200)) }
            print("chapters played: \(demo.server.finished.joined(separator: ", "))")
            print("sent in the practice window: \(demo.world.sentTo.joined(separator: ", "))")
            print("took the keyboard: \(tookKeyboard ? "yes, which is a fault" : "no")")
            NSApp.terminate(nil)
        }
    }
}
