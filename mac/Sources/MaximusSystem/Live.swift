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
    private var displays: (any NSObjectProtocol)?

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
        // Only the main display for now: the contract's display 1.
        let display: @MainActor (Int) -> CGRect? = { $0 == 1 ? CGDisplayBounds(CGMainDisplayID()) : nil }
        let hidden = HiddenApps(Set(settings.hiddenApps))
        let lister = ControlLister(hidden: hidden, screen: .real, clock: clock, displays: display)
        let finder = ControlFinder.real(isOwnKeyboard: { keyboard.isHeld })
        // From the first step on, and not only once a setting changes.
        keyboard.keeps = settings.keepFocus
        let reader = AccessibilityReader(hidden: hidden, finder: finder, displays: display)
        let stand = TryOutLink(reader: reader, clock: clock, checkWindow: { reader.checkWindow(reply: $0) }) {
            guard let point = CGEvent(source: nil)?.location, let area = display(1), area.contains(point) else { return nil }
            return DisplaySpace.point(point, in: area)
        }
        let tryOut = server == nil ? stand : nil
        let session = Session(
            core: core, screen: ScreenCapture(hidden: { hidden.now }), microphone: Microphone(), targets: reader,
            input: RealInput(
                permit: RealInputPermit(), reader: reader, hidden: hidden, keyboard: keyboard, displays: display),
            link: server?.link ?? stand, clock: clock, destination: server?.name ?? "this Mac only", speed: settings.actionSpeed, keyboard: keyboard, controls: lister,
            isTypingPassword: { IsSecureEventInputEnabled() }, hearing: hearing, heardHere: heardHere, sound: Speakers())
        session.frontApp = { [front] in front.bundle(at: $0) }
        tryOut?.session = session
        if let tryOut { lister.onEnd = { [weak tryOut] in tryOut?.read($0) } }
        let pointer = PointerGate.real(hidden, clock: clock) { [weak session] point in
            guard let area = display(1) else { return }
            // On another display it is not over anything that Maximus sees.
            let place = point.flatMap { area.contains($0) ? DisplaySpace.point($0, in: area) : nil }
            session?.pointer(at: place, display: 1)
        }
        watcher = PersonWatcher(
            password: .real(finder) { [weak session] in session?.passwordField(focused: $0) },
            onNotice: { [weak session] notice in
                switch notice {
                case .used(let act): session?.personDid(act)
                case .escape: session?.escape()
                case .nothing: break
                }
            },
            onPointer: { pointer.moved(to: $0) }, onLook: { pointer.lookAgain() })
        self.hidden = hidden
        self.tryOut = tryOut
        self.session = session
    }

    public func start() {
        watcher.start()
        front.start()
        // The pictures would go on showing a display that is no longer the main one.
        displays = displays ?? NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak session] _ in MainActor.assumeIsolated { session?.lookAfresh() } }
    }
    public func end() {
        watcher.stop()
        front.stop()
        displays.map(NotificationCenter.default.removeObserver)
        displays = nil
    }

    /// From now on, nothing in these apps is seen, read, clicked or typed into.
    public func hide(_ apps: Set<String>) {
        hidden.replace(apps)
        session.appsHidden()
        tryOut?.forgetPicture()
    }
}
