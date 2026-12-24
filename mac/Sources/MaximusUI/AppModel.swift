import AppKit
import MaximusDemo
import MaximusKit
import Observation

/// The real screen, microphone and input, joined to the Rust core. Made only after the person turns it on.
@MainActor public struct LiveComputer {
    public let session: Session
    public let tryOut: any TryingOut
    public let start: @MainActor () -> Void
    public let end: @MainActor () -> Void
    /// The person changed which apps are hidden.
    public let hide: @MainActor (Set<String>) -> Void
    public init(
        session: Session, tryOut: any TryingOut, start: @escaping @MainActor () -> Void,
        end: @escaping @MainActor () -> Void, hide: @escaping @MainActor (Set<String>) -> Void = { _ in }
    ) {
        self.hide = hide
        self.session = session
        self.tryOut = tryOut
        self.start = start
        self.end = end
    }
}

/// What the bar, the windows and the menu share.
@MainActor @Observable public final class AppModel {
    public private(set) var settings: AppSettings
    public private(set) var demo: Demo?
    public private(set) var live: LiveComputer?
    public private(set) var session: Session
    public var isMinimised = false
    public var fieldText = ""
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
    @ObservationIgnored private let makeLive: (AppSettings) throws -> LiveComputer

    public init(
        store: any SettingsStoring, permissions: any PermissionAsking, clock: any SessionClock,
        answersForPerson: Bool = false, liveObstacle: String?,
        makeLive: @escaping (AppSettings) throws -> LiveComputer
    ) {
        let settings = store.load()
        let demo = Demo(clock: clock, answersForPerson: answersForPerson, settings: settings)
        self.store = store
        self.permissions = permissions
        self.clock = clock
        self.answersForPerson = answersForPerson
        self.liveObstacle = liveObstacle
        self.makeLive = makeLive
        self.settings = settings
        self.demo = demo
        session = demo.session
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
        if live != nil { session.apply(next) }
        if old.shortcut != next.shortcut { useShortcut() }
    }

    public func useShortcut() {
        problem = onShortcut(settings.shortcut) ? nil : "Another app already uses \(settings.shortcut.words). Choose another shortcut."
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
                var asked = settings
                asked.useThisComputer = true
                let next = try makeLive(asked)
                session.shutDown()
                demo?.server.halt()
                demo = nil
                live = next
                session = next.session
                next.start()
                session.connect()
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
        let wasLive = live != nil
        endLive()
        practise()
        if wasLive { useThisComputer(true) }
    }

    public func submitField() {
        let text = fieldText
        fieldText = ""
        session.submit(text)
    }

    /// The shortcut: opens the bar ready to type, or minimises it. A task keeps going either way.
    public func toggleBar() {
        isMinimised.toggle()
        if !isMinimised { fieldRequests += 1 }
    }

    /// Command and D.
    public func switchVoiceAndTyping() {
        session.toggleMicrophone()
        guard session.microphone != .on else { return }
        isMinimised = false
        fieldRequests += 1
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
