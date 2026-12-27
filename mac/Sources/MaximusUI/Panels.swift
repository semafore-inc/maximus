import AppKit
import MaximusKit
import SwiftUI

extension NSWindow.Level {
    /// Below open menus, because the person needs those.
    static let bar = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 1)
    /// Above open menus, because a mark can be for something in one.
    static let marks = NSWindow.Level(rawValue: NSWindow.Level.popUpMenu.rawValue + 1)
    /// Above the marks, so that nothing the server draws can cover a question.
    static let question = NSWindow.Level(rawValue: NSWindow.Level.marks.rawValue + 1)
}

/// A floating panel that takes the keyboard without bringing Maximus to the front, so the person's app stays active.
/// It drops every event with Maximus's own mark, so Maximus can never press its own buttons.
public final class OwnPanel: NSPanel {
    public var onVoiceSwitch: (() -> Void)?
    public var onMove: ((Int) -> Void)?

    public init(content: some View, fitsContent: Bool = true) {
        super.init(
            contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        level = .statusBar
        backgroundColor = .clear
        isOpaque = false
        hasShadow = false
        isReleasedWhenClosed = false
        hidesOnDeactivate = false
        // "Hide Others" in another app would take away the words that the screen is sent, and Stop with them.
        canHide = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        let host = NSHostingView(rootView: content)
        host.sizingOptions = fitsContent ? [.intrinsicContentSize] : []
        contentView = host
    }

    private var isGivingUp = false

    public override var canBecomeKey: Bool { !ignoresMouseEvents && !isGivingUp }

    /// macOS has no call for this. A panel that leaves the screen loses the keyboard to the app in front, and then it
    /// comes back without asking for it.
    func giveUpKeyboard() {
        guard isKeyWindow else { return }
        isGivingUp = true
        orderOut(nil)
        orderFrontRegardless()
        isGivingUp = false
    }

    public override func sendEvent(_ event: NSEvent) {
        guard Self.accepts(event) else { return }
        super.sendEvent(event)
    }

    public static func accepts(_ event: NSEvent) -> Bool {
        guard let source = event.cgEvent else { return true }
        return !OwnEvents.isOwn(source)
    }

    public override func performKeyEquivalent(with event: NSEvent) -> Bool {
        guard Self.accepts(event) else { return true }
        // A key that is still held down was meant for whatever was there before.
        if event.type == .keyDown, event.isARepeat { return true }
        let held = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
        if held == .command, event.charactersIgnoringModifiers == "d", let onVoiceSwitch {
            onVoiceSwitch()
            return true
        }
        if held.isSuperset(of: [.control, .option]), let onMove, let key = event.specialKey, key == .leftArrow || key == .rightArrow {
            onMove(key == .leftArrow ? -1 : 1)
            return true
        }
        return super.performKeyEquivalent(with: event)
    }

    /// The app counts Escape for all its windows in one place, so the panel itself does nothing with it.
    public override func cancelOperation(_ sender: Any?) {}
}

/// Puts the bar at the top of the screen, lets it be dragged, and settles it in the nearest of its three places.
@MainActor public final class BarWindow {
    public let panel: OwnPanel
    private let model: AppModel
    private var observers: [Any] = []
    private var dragged = false
    /// Where the bar went because Maximus needs what is below, and the points that have to stay free.
    private var away: BarSpot?
    private var aims: [NSPoint] = []
    /// What Maximus types into.
    private var field: NSRect?
    private let isSeen: (NSWindow) -> Bool

    /// - Parameter isSeen: whether any of the window is on a screen. Tests answer for themselves.
    public init(model: AppModel, isSeen: @escaping (NSWindow) -> Bool = { $0.isVisible && $0.occlusionState.contains(.visible) }) {
        self.model = model
        self.isSeen = isSeen
        panel = OwnPanel(content: BarRoot(model: model))
        panel.title = "Maximus"
        panel.isMovableByWindowBackground = true
        panel.onVoiceSwitch = { [weak model] in model?.switchVoiceAndTyping() }
        panel.onMove = { [weak self, weak model] step in
            model?.change { $0.corner = $0.corner.moved(by: step) }
            self?.away = nil
            self?.settle()
        }
        let centre = NotificationCenter.default
        observers = [
            centre.addObserver(forName: NSWindow.didResizeNotification, object: panel, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.settle() }
            },
            centre.addObserver(forName: NSWindow.willMoveNotification, object: panel, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.beganDrag() }
            },
            centre.addObserver(
                forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
            ) { [weak self] _ in MainActor.assumeIsolated { self?.settle() } },
            // Whatever took it away, or brought it back.
            centre.addObserver(forName: NSWindow.didChangeOcclusionStateNotification, object: panel, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.look() }
            },
        ]
        model.lookAtBar = { [weak self] in self?.look() }
        model.makeWay = { [weak self] in self?.makeWay(for: $0, on: $1) ?? false }
        model.leaveMarks = { [weak self] in self?.leaveMarks($0) }
        model.leaveField = { [weak self] in self?.leave($0) }
        watchQuestion()
        look()
    }

    private func watchQuestion() {
        withObservationTracking {
            let level: NSWindow.Level = model.session.approval == nil ? .bar : .question
            if panel.level != level { panel.level = level }
        } onChange: { [weak self] in
            Task { @MainActor in self?.watchQuestion() }
        }
    }

    public func show(takingKeyboard: Bool) {
        fit()
        settle()
        if takingKeyboard { panel.makeKeyAndOrderFront(nil) } else { panel.orderFrontRegardless() }
        look()
    }

    public func hide() {
        panel.orderOut(nil)
        look()
    }

    /// Whether anybody can see the bar decides whether pictures may leave.
    public func look() { model.bar(isShown: isSeen(panel)) }

    /// The bar grows downwards, so its top stays where it is.
    public func fit() {
        guard let size = panel.contentView?.fittingSize, size.width > 0 else { return }
        panel.setContentSize(size)
    }

    /// macOS does not tell an app when a window drag ends, so this looks for the button to come up.
    private func beganDrag() {
        guard !dragged else { return }
        dragged = true
        let timer = Timer(timeInterval: 0.05, repeats: true) { [weak self] timer in
            MainActor.assumeIsolated {
                guard NSEvent.pressedMouseButtons & 1 == 0 else { return }
                self?.dropped()
            }
            if NSEvent.pressedMouseButtons & 1 == 0 { timer.invalidate() }
        }
        RunLoop.main.add(timer, forMode: .common)
    }

    private func dropped() {
        guard dragged, let screen = panel.screen ?? NSScreen.main else { return }
        dragged = false
        away = nil
        model.change { $0.corner = .nearest(to: panel.frame.midX - screen.frame.minX, in: screen.frame.width) }
        settle()
    }

    public func settle() {
        guard !dragged, let area = (panel.screen ?? NSScreen.main)?.visibleFrame else { return }
        let home = model.settings.corner, size = panel.frame.size
        // A bar that moved off a field while it asks would jump just as the person presses.
        let staysPut = field != nil && model.session.approval != nil
        let spot = staysPut ? away ?? BarSpot(corner: home) : BarSpot.choose(home: home, now: away, size: size, in: area, clearOf: aims, field: field)
        away = spot == BarSpot(corner: home) ? nil : spot
        let frame = spot.frame(of: size, in: area)
        panel.setFrameTopLeftPoint(NSPoint(x: frame.minX, y: frame.maxY))
    }

    /// Pictures leave the bar out, so the server cannot know what it covers. A step on a control below it would be read as
    /// one on the bar, and refused. The points count until the work is over, also while the card of a question makes the bar larger.
    /// - Returns: whether the bar had to move.
    private func makeWay(for points: [ScreenPoint], on display: Int) -> Bool {
        // Display 1 is the main one, whose menu bar is where macOS begins to count.
        guard display == 1, let screen = NSScreen.screens.first?.frame else { return false }
        (aims, field) = (Self.places(points, on: screen), nil)
        let before = panel.frame.origin
        settle()
        return panel.frame.origin != before
    }

    /// Marks begin and end no step, so the field stays the one that Maximus types into.
    private func leaveMarks(_ points: [ScreenPoint]) {
        guard let screen = NSScreen.screens.first?.frame else { return }
        aims = Self.places(points, on: screen)
        settle()
    }

    private static func places(_ points: [ScreenPoint], on screen: NSRect) -> [NSPoint] {
        points.map { NSPoint(x: screen.minX + $0.x / 1000 * screen.width, y: screen.maxY - $0.y / 1000 * screen.height) }
    }

    /// Keys reach a field below the bar as well, but the person wants to see what is typed. The field can be on any display.
    private func leave(_ frame: CGRect) {
        guard let screen = NSScreen.screens.first?.frame else { return }
        (aims, field) = ([], BarSpot.turned(frame, under: screen))
        settle()
    }
}

struct BarRoot: View {
    let model: AppModel
    var body: some View {
        Group {
            if model.isMinimised, model.needsStrip { SendingStrip(model: model) } else { BarView(model: model) }
        }
        .textSize(model.settings.textSize)
    }
}

struct OverlayRoot: View {
    let model: AppModel
    var body: some View {
        OverlayView(session: model.session).textSize(model.settings.textSize)
    }
}

/// The drawings over the real screen. Clicks pass through, and nothing here takes the keyboard. The bar, Escape and "clear that"
/// remove drawings: an X beside one would lie on its neighbour.
@MainActor public final class ScreenOverlay {
    private let panel: OwnPanel
    private let model: AppModel
    private let show: (OwnPanel) -> Void
    private var observer: Any?

    /// - Parameter show: puts a window on the screen. Tests only look at it.
    public init(model: AppModel, show: @escaping (OwnPanel) -> Void = { $0.orderFrontRegardless() }) {
        self.model = model
        self.show = show
        panel = Self.panel(for: OverlayRoot(model: model))
        observer = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.place() } }
        watch()
    }

    static func panel(for drawings: some View) -> OwnPanel {
        let panel = OwnPanel(content: drawings.ignoresSafeArea(), fitsContent: false)
        panel.level = .marks
        panel.ignoresMouseEvents = true
        panel.setAccessibilityElement(false)
        return panel
    }

    /// Whatever took it away, a new drawing brings it back.
    private func watch() {
        withObservationTracking {
            _ = model.session.drawings
            place()
        } onChange: { [weak self] in
            Task { @MainActor in self?.watch() }
        }
    }

    private func place() {
        guard let screen = NSScreen.screens.first else { return panel.orderOut(nil) }
        panel.setFrame(screen.frame, display: true)
        show(panel)
    }
}
