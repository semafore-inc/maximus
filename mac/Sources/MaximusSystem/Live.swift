import AppKit
import Carbon.HIToolbox
import CoreGraphics
import MaximusKit
import MaximusRustCore

/// Proof that the app itself was started. Real input cannot be created without one, and only this file can make one, so no
/// test can reach the person's mouse and keyboard.
public struct RealInputPermit: Sendable {
    fileprivate init() {}
}

/// Joins the real screen, microphone, Accessibility and input to the Rust core.
@MainActor public final class Live {
    public let session: Session
    /// Stands in while there is no server.
    public let tryOut: TryOutLink?
    private let watcher: PersonWatcher

    private let hidden: HiddenApps
    private let front = FrontApps()
    /// Keeps the pictures on the display that the person works on.
    private let watch: DisplayWatch
    private var displays: (any NSObjectProtocol)?
    private var forward: (any NSObjectProtocol)?

    /// The computer below is the person's own. Tests have to bring a made-up one.
    static let isTest = NSClassFromString("XCTestCase") != nil || CommandLine.arguments.contains { $0.contains(".xctest") }

    /// - Parameters:
    ///   - server: the connection, and what the bar calls the place that the screen goes to.
    ///   - hearing: turns speech into words on this Mac. Without it, the server gets the sound.
    ///   - heardHere: whether this Mac could do that.
    public init(
        settings: AppSettings, keyboard: OwnKeyboard, server: (link: any ServerLink, name: String)? = nil,
        hearing: (any WordHearing)? = nil, heardHere: HeardHere? = nil
    ) {
        precondition(!Self.isTest, "A test must never reach the real screen, microphone or input")
        let core = RustCore(settings: settings.core)
        let clock = SystemClock()
        // The main display is the contract's display 1, and the others follow: see `DisplayList`.
        let display: @MainActor (Int) -> CGRect? = { DisplayList.real.bounds($0) }
        let watch = DisplayWatch(clock: clock)
        let hidden = HiddenApps(Set(settings.hiddenApps))
        let lister = ControlLister(hidden: hidden, screen: .real, clock: clock, displays: display)
        let finder = ControlFinder.real(isOwnKeyboard: { keyboard.isHeld }, isLeaving: { keyboard.isLeaving })
        // From the first step on, and not only once a setting changes.
        keyboard.keeps = settings.keepFocus
        let reader = AccessibilityReader(hidden: hidden, finder: finder, displays: display)
        let stand = TryOutLink(reader: reader, clock: clock, checkWindow: { reader.checkWindow(reply: $0) }) {
            guard let point = CGEvent(source: nil)?.location, let area = display(1), area.contains(point) else { return nil }
            return DisplaySpace.point(point, in: area)
        }
        let tryOut = server == nil ? stand : nil
        let session = Session(
            core: core, screen: ScreenCapture(watch: watch, hidden: { hidden.now }), microphone: Microphone(), targets: reader,
            input: RealInput(
                permit: RealInputPermit(), reader: reader, hidden: hidden, keyboard: keyboard, displays: display),
            link: server?.link ?? stand, clock: clock, destination: server?.name ?? "this Mac only", speed: settings.actionSpeed, keyboard: keyboard, controls: lister,
            isTypingPassword: { IsSecureEventInputEnabled() }, hearing: hearing, heardHere: heardHere, sound: Speakers())
        session.frontApp = { [front] in front.bundle(at: $0) }
        session.frontWindow = { [weak watch] in watch?.frontPart(on: $0) }
        tryOut?.session = session
        if let tryOut { lister.onEnd = { [weak tryOut] in tryOut?.read($0) } }
        let pointer = PointerGate.real(hidden, clock: clock) { [weak session, weak watch] point in
            let list = DisplayList.real
            watch?.pointer(at: point)
            // Without a place, the last one is forgotten. That is so over a hidden app.
            guard let point, let number = list.number(at: point), let area = list.bounds(number) else {
                session?.pointer(at: nil, display: 1)
                return
            }
            session?.pointer(at: DisplaySpace.point(point, in: area), display: number)
        }
        watcher = PersonWatcher(
            password: .real(finder) { [weak session] in session?.passwordField(focused: $0) },
            onNotice: { [weak session, weak watch] notice in
                switch notice {
                case .used(let act):
                    session?.personDid(act)
                    if act == .click { watch?.frontChanged() }
                case .escape: session?.escape()
                case .nothing: break
                }
            },
            onPointer: { pointer.moved(to: $0) }, onLook: { pointer.lookAgain() })
        self.hidden = hidden
        self.watch = watch
        self.tryOut = tryOut
        self.session = session
    }

    public func start() {
        watcher.start()
        front.start()
        // The pictures would go on showing a display that is no longer the main one.
        displays = displays ?? NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak session, weak watch] _ in
            MainActor.assumeIsolated {
                watch?.look()
                session?.lookAfresh()
            }
        }
        forward = forward ?? NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak watch] _ in MainActor.assumeIsolated { watch?.frontChanged() } }
        watch.frontChanged()
    }
    public func end() {
        watcher.stop()
        front.stop()
        displays.map(NotificationCenter.default.removeObserver)
        forward.map(NSWorkspace.shared.notificationCenter.removeObserver)
        (displays, forward) = (nil, nil)
    }

    /// From now on, nothing in these apps is seen, read, clicked or typed into.
    public func hide(_ apps: Set<String>) {
        hidden.replace(apps)
        session.appsHidden()
        tryOut?.forgetPicture()
    }
}
