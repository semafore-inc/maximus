import AppKit
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import MaximusSignIn
import SwiftUI

@testable import MaximusUI

/// Pictures of Maximus's own windows. Each window draws itself into a bitmap, so the screen is never read.
@MainActor final class Snapshots {
    private let folder: URL
    private var count = 0

    init(folder: URL) {
        self.folder = folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    private static func picture(_ view: NSView) -> NSImage? {
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        let image = NSImage(size: view.bounds.size)
        image.addRepresentation(bitmap)
        return image
    }

    private func save(_ image: NSImage, as name: String) {
        count += 1
        let file = folder.appendingPathComponent(String(format: "%02d-%@.png", count, name))
        try? image.representations.compactMap { $0 as? NSBitmapImageRep }.first?.representation(using: .png, properties: [:])?.write(to: file)
    }

    // MARK: Without showing anything

    /// Draws every window's states, in light and dark.
    /// - Returns: the names of all that should be there now, also of those that could not be drawn.
    func renderAll() -> [String] {
        [false, true].flatMap { dark in
            drawings(dark).map { name, image in
                let name = name + (dark ? "-dark" : "")
                if let image { save(image, as: name) }
                return name
            }
        }
    }

    private func drawings(_ dark: Bool) -> [(name: String, image: NSImage?)] {
        let bars = Self.moments.map { ("bar-\($0.state)", bar(Self.model(at: $0.state, in: $0.chapter), dark)) }
        let chat = [
            Detail("App", "WhatsApp"), Detail("Control", "Send"), Detail("Type a message to Mom", "Hi"),
            Detail("Text", String(repeating: "The garden party is on Saturday at three.\nPlease bring a chair.\n", count: 60)),
        ]
        let manyLinks = chat + (1...40).map { Detail("Link", "https://garden.example.com/plants/\($0)") }
        func question(_ sentence: String, _ lines: [Detail], _ details: [Detail]) -> Approval {
            Approval(id: "a", digest: "d", summary: sentence, lines: lines, details: details)
        }
        let cut = Detail.notShown(53_000, of: 173_000, code: String(repeating: "0a1b2c3d", count: 8))
        let long = "Send “Hello everyone, the garden party is … and bring a chair.” (1240 characters) to Mom in WhatsApp?"
        let questions = [
            ("short", question("Send “Hi” to Mom in WhatsApp?", [], chat), false),
            ("details", question("Send “Hi” to Mom in WhatsApp?", [], chat), true),
            ("file", question("Send “Hi” to Mom in WhatsApp?", [Detail("With it", "garden.pdf")], chat), false),
            ("long", question(long, [], chat), false),
            ("chat", question("Send “Dear neighbours, thank you for the … see you all on Sunday!” (640 characters) to Garden club in WhatsApp?", [], manyLinks), false),
            ("chat-details", question("Send “Dear neighbours, thank you for the … see you all on Sunday!” (640 characters) to Garden club in WhatsApp?", [], manyLinks), true),
            ("mail-key", question("Send “See you on Sunday” to mom@example.com in Safari?", [Detail("Files in the window", "garden.pdf"), Detail("Subject", "Garden")], manyLinks), false),
            ("terminal", question("Run “/” in Terminal, together with “$ rm -rf”?", [Detail("Not certain", "The whole command. Look at the window first"), Detail("Runs", "At once, because it ends the line")], chat), false),
            ("lines", question("Run “cd garden && ⏎ rm -rf build” in Terminal?", [Detail("Runs", "Each of its 2 lines by itself")], chat), false),
            ("middle", question("Type “tmp/” into “shell” in Terminal, together with “$ rm -rf build”?", [Detail("Not certain", "The whole command. Look at the window first")], chat), false),
            ("pay", question("Click “Place your order” in Safari?", [Detail("Total", "$12.99"), Detail("Window", "Garden shop")], chat), false),
            ("not-read", question("Send in Mail?", [Detail("Not read", "A part of this window. Look at it first"), Detail("Not certain", "Whom it goes to. Look at the window first")], [cut]), false),
            // More warnings than lines, which the core puts into one.
            ("uncertain", question("Type “Hi Priya, ⏎ Here is the spring bookin … une. ⏎ Best, ⏎ Marta” (139 characters) into “Message” in Mail?", [Detail("Careful", "Not read: What this would affect. Look at the window first. Not certain: Whether this sends it, and to whom. Look at the window first. Not certain: What is typed there already. Look at the window first. May send: Each of its 4 lines by itself"), Detail("With it", "garden.pdf")], chat), false),
        ].map { name, asked, isOpen in
            ("approval-\(name)", draw(ApprovalCard(approval: asked, showsDetails: isOpen) { _ in }.frame(width: 420).background(Look.card), nil, dark))
        } + [("approval-spoken", draw(ApprovalCard(approval: question("Send “Hi” to Mom in WhatsApp?", [], chat), hearsYes: true) { _ in }.frame(width: 340).background(Look.card), nil, dark))]
        let (talkative, server, _) = Self.pretendServer()
        talkative.session.submit("Tell me about gardens")
        let task: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1]
        let words = String(repeating: "Roses like the sun, and ferns like the shade. ", count: 40)
        server.onEvent?(.task(.object(task.merging(["state": "working", "title": "Gardens"]) { $1 })))
        server.onEvent?(.say(.object(task.merging(["text": .string(words)]) { $1 })))
        server.onEvent?(.task(.object(task.merging(["state": "done"]) { $1 })))
        let stopped = Self.model()
        stopped.session.setMicrophone(on: true)
        stopped.session.stop()
        let (silent, deaf, _) = Self.pretendServer()
        silent.session.setMicrophone(on: true)
        deaf.onEvent?(.ready(["v": 1, "epoch": 1]))
        deaf.onEvent?(.voice(false))
        let extra = [
            ("bar-stopped-microphone-on", bar(stopped, dark)), ("bar-stopped-hearing", bar(silent, dark)),
            ("bar-long-answer", bar(talkative, dark)),
        ]
        let links: [(String, LinkState, Bool)] = [
            ("connected", .connected, true), ("resting", .resting, false), ("connecting", .connecting, false),
            ("trying-again", .tryingAgain("The server does not answer"), false),
            ("refused", .refused("The token was not accepted."), false),
            ("starting", .waiting(.starting(minutes: 12)), false), ("held", .waiting(.held(isLong: false)), false),
            ("full", .waiting(.full), false), ("cannot-start", .waiting(.cannotStart), false),
            ("made-room", .waiting(.madeRoom), false),
        ]
        let connections = links.map { name, state, isUp in
            let (model, link, _) = Self.pretendServer()
            link.onEvent?(.link(state))
            link.onEvent?(.connection(up: isUp))
            return ("bar-server-\(name)", bar(model, dark))
        }
        // The longest thing that the core says about itself.
        let unheard = [("bar-server-silent", TextSize.standard), ("bar-server-silent-larger-text", .larger)].map { name, size in
            let (model, link, clock) = Self.pretendServer(size: size)
            model.session.submit("Make it a bar chart")
            link.onEvent?(.task(["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": "Charting"]))
            clock.advance(by: 80_000)
            model.session.submit("Make it a bar chart")
            clock.advance(by: 80_000)
            return (name, bar(model, dark))
        }
        let lives = [("live", TextSize.standard, false), ("live-larger-text", .larger, false), ("live-paused", .standard, true)].map { name, size, isPaused in
            let model = Self.pretendServer(size: size, isLive: true).model
            model.pauseScreen(isPaused)
            return ("bar-\(name)", bar(model, dark))
        }
        let longWords = "I opened the page about the garden party and read the date. Then I opened the calendar, but could not find Saturday in it, so nothing was put in."
        let tries: [(String, TextSize, String?, Bool)] = [
            ("bar-not-finished", .standard, "I opened the page, but couldn't find Saturday in your calendar", true),
            ("bar-not-finished-larger-text", .larger, "I opened the page, but couldn't find Saturday in your calendar", true),
            ("bar-not-finished-long", .standard, longWords, true), ("bar-not-finished-without-a-word", .standard, nil, true),
            ("bar-not-finished-paused", .standard, longWords, false),
        ]
        let firstTry = tries.map { name, size, said, canSend in
            let (model, link, _) = Self.pretendServer(size: size)
            model.session.submit("Open the page about the garden party and put it into my calendar for Saturday at three")
            Self.fail(link, saying: said)
            if !canSend { model.pauseScreen(true) }
            return (name, bar(model, dark))
        } + [("bar-not-finished-from-the-steps", bar(Self.stuckAfterAStep(), dark))]
        let done = [("bar-done", "Your chart shows bars now"), ("bar-done-two-lines", "I put the garden party into your calendar for Saturday at three")].map { name, said in
            let (model, link, _) = Self.pretendServer()
            model.session.submit("Make it a bar chart")
            Self.end(link, as: "done", saying: said)
            return (name, bar(model, dark))
        }
        let guided = Self.modes.map { mode in ("bar-\(mode.name)", bar(Self.guided(mode.mode, title: mode.title, saying: mode.said), dark)) }
        let open = [("bar-details", false, TextSize.standard), ("bar-details-live", true, .standard), ("bar-details-live-larger-text", true, .larger)].map { name, isLive, size in
            let (model, link, _) = Self.pretendServer(size: size, isLive: isLive)
            if isLive { link.onEvent?(.ready(["v": 1, "epoch": 1, "live": true, "hosted": "models.example.com"])) }
            model.showsDetails = true
            return (name, bar(model, dark))
        }
        let places: [(String, String, JSONValue?)] = [
            ("this-mac", Destination.thisMac.name, nil), ("this-mac-hosted-model", Destination.thisMac.name, "models.example.com"),
            ("server-hosted-model", "maximus.example.com", "models.example.com"),
        ]
        let onward = places.map { name, place, hosted in
            let (model, link, _) = Self.pretendServer(isLive: true)
            model.session.destination = place
            link.onEvent?(.ready(.object(["v": 1, "epoch": 1, "live": true, "voice": false].merging(hosted.map { ["hosted": $0] } ?? [:]) { $1 })))
            return ("bar-live-\(name)", bar(model, dark))
        }
        let strip = [("bar-live-minimised", draw(SendingStrip(model: Self.pretendServer(isLive: true).model), nil, dark))]
        let larger = [("bar-review-larger-text", bar(Self.model(at: .review, in: "email", size: .larger), dark))]
        let settings = [("settings", Self.model()), ("settings-this-computer", Self.pretendTryOut(core: RustCore())), ("settings-server", Self.pretendServer().model)].map { name, model in
            (name, draw(SettingsView(model: model), NSSize(width: 560, height: 1500), dark))
        }
        let accounts = Self.accounts.map { name, account, state in
            (name, draw(SettingsView(model: Self.pretendServer(account: account, state: state).model), NSSize(width: 560, height: 1750), dark))
        }
        let models: [(String, ModelChoice, LocalState)] = [
            ("settings-model-without-a-key", .usual, .needsKey), ("settings-model", .hosted("inkling-2-small"), .running),
            ("settings-model-refused", .usual, .failed("OpenRouter does not take this key")),
            ("settings-own-model", .own(OwnModel(address: "http://192.168.1.20:8000/v1", name: "my-model")), .running),
        ]
        let locals = models.map { name, choice, state in
            (name, draw(SettingsView(model: Self.pretendLocal(choice, state)), NSSize(width: 560, height: 1750), dark))
        }
        let hearing = Self.hearing.map { name, state in
            (name, draw(SettingsView(model: Self.pretendServer(hearing: FakeHearingFiles(state)).model), NSSize(width: 560, height: 1650), dark))
        }
        let gaps: [(String, Missing)] = [
            ("paused", .paused),
            ("server", .server), ("key", .key), ("connection", .connection), ("screen", .permission(.screen, wasAllowed: false)),
            ("screen-older-copy", .permission(.screen, wasAllowed: true)), ("microphone", .permission(.microphone, wasAllowed: false)),
            ("clicking", .permission(.accessibility, wasAllowed: false)),
        ]
        let missing = gaps.map { name, missing in ("bar-missing-\(name)", bar(Self.lacking(missing), dark)) }
        let listening = [
            ("bar-listening-by-itself", bar(Self.listening(), dark)),
            ("bar-listening-minimised", draw(SendingStrip(model: Self.listening()), nil, dark)),
        ]
        let overlay = [("drawings", draw(
            OverlayView(session: Self.model(in: "drawings") { $0.drawings.count == 4 }.session).background(Color(nsColor: .windowBackgroundColor)), NSSize(width: 980, height: 600), dark))]
        return (bars + questions + extra + connections + unheard + lives + firstTry + done + guided + open + onward + strip + larger + settings + accounts + locals + hearing + missing + listening + overlay).map { ($0.0, $0.1) }
    }

    static var accounts: [(name: String, account: Account, state: LinkState)] {
        let start = Date(timeIntervalSince1970: 1_790_000_000)
        let devices = [
            SignedInDevice(id: "a", isThis: true, since: start, used: start.addingTimeInterval(90_000)),
            SignedInDevice(id: "b", isThis: false, since: start.addingTimeInterval(-900_000), used: start.addingTimeInterval(-200_000)),
        ]
        let signIn = LinkState.refused(ServiceProblem.signInAgain.words)
        return [
            ("settings-hosted-signed-out", .pretend(), signIn), ("settings-hosted-signing-in", .pretend(.signingIn), signIn),
            ("settings-hosted-signed-in", .pretend(.signedIn, devices: devices), .resting),
            ("settings-hosted-daily-limit", .pretend(.signedIn, devices: devices), .refused(ServiceProblem.dailyLimit.words)),
        ]
    }

    static let hearing: [(name: String, state: HearingFilesState)] = [
        ("settings-speech-missing", .missing(left: 707_000_000, of: 707_000_000)), ("settings-speech-loading", .loading(done: 210_000_000, of: 707_000_000)),
        ("settings-speech-ready", .ready), ("settings-speech-offline", .failed(.offline, left: 300_000_000)),
    ]

    /// Each state, and a chapter that reaches it.
    static let moments: [(state: BarState, chapter: String?)] = [
        (.idle, nil), (.listening, "chart"), (.working, "chart"), (.paused, "takeover"), (.offline, "offline"),
        (.review, "email"), (.failed, nil),
    ]

    static func model(at state: BarState, in chapter: String?, size: TextSize = .standard) -> AppModel {
        guard state != .failed else { return pretendTryOut(core: FailedCore()) }
        // A little later while it works, so that there is something to read.
        return model(size: size, in: chapter, laterMs: state == .listening || state == .working ? 500 : 0) { $0.bar == state }
    }

    static func model(
        size: TextSize = .standard, in chapter: String? = nil, laterMs: UInt64 = 0, until isReached: (Session) -> Bool = { _ in true }
    ) -> AppModel {
        var settings = AppSettings()
        settings.textSize = size
        let clock = ManualClock()
        let (model, demo) = withStory(settings, clock: clock)
        if let chapter = Story.chapters.first(where: { $0.id == chapter }) { demo.server.play(chapter) }
        for _ in 0..<6000 where !isReached(model.session) {
            clock.advance(by: 20)
            // Questions on the way to the one that is wanted.
            if let card = model.session.approval, model.session.canSayYes, !isReached(model.session) { model.session.answer(card, yes: true) }
        }
        clock.advance(by: laterMs)
        return model
    }

    /// The app with the made-up computer and its scripted server, and everything that a request needs.
    static func withStory(_ settings: AppSettings = AppSettings(), store: MemorySettings? = nil, clock: ManualClock) -> (model: AppModel, demo: Demo) {
        var settings = settings
        if settings.destination == .notChosen { settings.destination = .server(address: "maximus.example.com") }
        let store = store ?? MemorySettings(settings), demo = Demo(clock: clock, settings: settings)
        let model = AppModel(store: store, permissions: FakePermissions(.all()), clock: clock, canConnect: true, waitsForBar: false) { _ in
            LiveComputer(session: demo.session, tryOut: nil, start: {}, end: {})
        }
        return (model, demo)
    }

    /// The app without a server, where each part can be tried by hand. Behind it is the made-up computer.
    static func pretendTryOut(core: any Core) -> AppModel {
        let clock = ManualClock()
        return AppModel(store: MemorySettings(), permissions: FakePermissions(), clock: clock) { _ in
            LiveComputer(session: Demo(clock: clock, core: core).session, tryOut: NothingTried(), start: {}, end: {})
        }
    }

    static func lacking(_ missing: Missing) -> AppModel {
        let model = switch missing {
        case .server: pretendServer(destination: .notChosen).model
        case .connection: pretendServer(canConnect: false).model
        case .key: pretendLocal(.usual, .needsKey)
        case .permission(let permission, _): pretendServer(refused: [permission]).model
        case .paused: pretendServer(isLive: true).model
        }
        if missing == .paused { model.pauseScreen(true) }
        if case .permission(_, let wasAllowed) = missing { model.wasAllowed = { _ in wasAllowed } }
        if missing == .permission(.microphone, wasAllowed: false) { model.toggleMicrophone() } else {
            model.fieldText = "Open the garden page"
            model.submitField()
        }
        return model
    }

    /// Nobody pressed anything.
    static func listening() -> AppModel {
        let (model, link, _) = pretendServer()
        link.onEvent?(.ready(["v": 1, "epoch": 1]))
        return model
    }

    /// Runs the server in the app, which is made up here.
    static func pretendLocal(_ choice: ModelChoice, _ state: LocalState) -> AppModel {
        let clock = ManualClock(), local = PretendLocal(keys: state == .needsKey ? [] : ["openrouter"])
        var settings = AppSettings()
        (settings.destination, settings.model, settings.finishedSetup) = (.thisMac, choice, true)
        let model = AppModel(store: MemorySettings(settings), permissions: FakePermissions(.all()), clock: clock, canConnect: true, local: local) { _ in
            LiveComputer(session: Demo(clock: clock, core: RustCore()).session, tryOut: nil, start: {}, end: {})
        }
        local.state = state
        return model
    }

    /// Looks as if it was connected to a server. The link in it reaches nothing.
    static func pretendServer(size: TextSize = .standard, core: (any Core)? = nil, account: Account? = nil, hearing: (any HearingFilesLoading)? = nil, state: LinkState = .connected, isLive: Bool = false,
        destination: Destination = .server(address: "maximus.example.com"), canConnect: Bool = true, refused: [Permission] = []
    ) -> (model: AppModel, link: NoLink, clock: ManualClock) {
        let clock = ManualClock(), link = NoLink()
        var settings = AppSettings()
        settings.destination = account != nil ? .semafore : destination
        settings.textSize = size
        (settings.finishedSetup, settings.askedLiveScreen, settings.liveScreen) = (true, true, isLive)
        let model = AppModel(
            store: MemorySettings(settings), permissions: FakePermissions(.all(but: refused)), clock: clock, canConnect: canConnect, account: account, hearing: hearing
        ) { wish in
            let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
            return LiveComputer(
                session: Session(
                    core: core ?? RustCore(settings: wish.settings.core), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer,
                    input: computer, link: link, clock: clock, destination: wish.hosted == nil ? wish.server?.place.words ?? "nowhere" : wish.settings.destination.name),
                tryOut: nil, start: {}, end: {})
        }
        link.onEvent?(.link(state))
        link.onEvent?(.connection(up: state == .connected))
        if isLive { link.onEvent?(.ready(["v": 1, "epoch": 1, "live": true])) }
        return (model, link, clock)
    }

    /// Requests in which nothing is done for the person.
    static let modes: [(name: String, mode: String, title: String, said: String?)] = [
        ("showing", "show", "Where do I change the font", nil), ("helping", "help", "Waiting: the menu is open", "Click Insert at the top"),
        ("helping-looks", "help", "Help me add a chart", nil), ("watching", "watch", "Waiting: the download is finished", nil),
    ]

    static func guided(_ mode: String, title: String, saying words: String? = nil) -> AppModel {
        let (model, link, _) = pretendServer()
        model.session.submit("Please help me with this")
        guide(link, mode, title: "Looking")
        if let words { link.onEvent?(.say(["v": 1, "epoch": 1, "task": "t", "ask": 1, "text": .string(words)])) }
        guide(link, mode, title: title)
        return model
    }

    static func guide(_ link: NoLink, _ mode: String, title: String) {
        link.onEvent?(.task(["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": .string(title), "mode": .string(mode)]))
    }

    /// One step worked, the next was out of date, and the server gave up without a word. The bar says so from the steps.
    static func stuckAfterAStep() -> AppModel {
        let (model, link, _) = pretendServer()
        model.session.submit("Mark the title and make it blue")
        let step: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "ask": 1, "frame": 1, "display": 1]
        link.onEvent?(.task(.object(step.merging(["rev": 2, "state": "working", "title": "Working"]) { $1 })))
        link.onEvent?(.action(.object(step.merging(["rev": 2, "id": "a1", "kind": "note", "text": "Here"]) { $1 })))
        link.onEvent?(.action(.object(step.merging(["rev": 1, "id": "a2", "kind": "click", "x": 500, "y": 500, "target": ["label": "Title", "role": "button"]]) { $1 })))
        link.onEvent?(.task(.object(step.merging(["rev": 2, "state": "failed"]) { $1 })))
        return model
    }

    /// One step works, and then the server gives up.
    static func noteAndGiveUp(_ link: NoLink) {
        let step: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "ask": 1, "frame": 1, "display": 1, "rev": 1]
        link.onEvent?(.task(.object(step.merging(["state": "working", "title": "Working"]) { $1 })))
        link.onEvent?(.action(.object(step.merging(["id": "a1", "kind": "note", "text": "Here"]) { $1 })))
        link.onEvent?(.task(.object(step.merging(["state": "failed"]) { $1 })))
    }

    /// The server gives the first request up, as it does after some steps that did not work.
    static func fail(_ link: NoLink, ask: Int = 1, saying words: String? = "I opened the page, but couldn't find Saturday in your calendar") {
        end(link, ask: ask, as: "failed", saying: words)
    }

    /// The server works on a request, says something about it if it has words, and ends it.
    static func end(_ link: NoLink, ask: Int = 1, as state: String, saying words: String?) {
        let task: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": .number(Double(ask))]
        link.onEvent?(.task(.object(task.merging(["state": "working", "title": "Working"]) { $1 })))
        if let words { link.onEvent?(.say(.object(task.merging(["text": .string(words)]) { $1 }))) }
        link.onEvent?(.task(.object(task.merging(["state": .string(state)]) { $1 })))
    }

    final class NoLink: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        func connect() {}
        func disconnect() {}
        private(set) var sent: [(track: String, payload: JSONValue)] = []
        func send(track: String, payload: JSONValue) { sent.append((track, payload)) }
        private(set) var pictures = 0
        func send(_ frame: CapturedFrame) { pictures += 1 }
        func send(samples: [Float]) {}
        func drop(_ why: Dropping) {}
    }

    /// Answers as the Rust core does after a fault inside it.
    private final class FailedCore: Core {
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            #"[{"effect":"release_all"},{"effect":"capture","on":false},{"effect":"bar","state":"failed","text":"Maximus must be restarted"}]"#
        }
    }

    private final class NothingTried: TryingOut {
        let outcome = "Nothing tried yet."
        let picture = FakeScreen.picture(shade: 0.5, size: 160)
        let isBusy = false
    }

    private func bar(_ model: AppModel, _ dark: Bool) -> NSImage? { draw(BarRoot(model: model), nil, dark) }

    private func draw(_ view: some View, _ size: NSSize?, _ dark: Bool) -> NSImage? {
        let host = NSHostingView(rootView: view)
        host.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        // A window that is never shown gives the view what it needs to lay itself out.
        let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        window.contentView = host
        // A given size wins over what the view asks for, so that a long page is drawn to its end.
        if size != nil { host.sizingOptions = [] }
        window.setContentSize(size ?? host.fittingSize)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        return Self.picture(host)
    }
}
