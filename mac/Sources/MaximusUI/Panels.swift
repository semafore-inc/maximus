import AppKit
import MaximusKit
import SwiftUI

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

    /// A demo run only shows itself. The person may be typing in another app at that moment.
    public var neverTakesKeyboard = false

    private var isGivingUp = false

    public override var canBecomeKey: Bool { !ignoresMouseEvents && !neverTakesKeyboard && !isGivingUp }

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

/// The practice window during a demo run. It can be watched, but it never takes the keyboard.
public final class WatchOnlyWindow: NSWindow {
    public override var canBecomeKey: Bool { false }
    public override var canBecomeMain: Bool { false }
}

/// Puts the bar at the top of the screen, lets it be dragged, and settles it in the nearest of its three places.
@MainActor public final class BarWindow {
    public let panel: OwnPanel
    private let model: AppModel
    private var observers: [Any] = []
    private var dragged = false
    private let isSeen: (NSWindow) -> Bool

    /// - Parameter isSeen: whether any of the window is on a screen. Tests answer for themselves.
    public init(model: AppModel, isSeen: @escaping (NSWindow) -> Bool = { $0.isVisible && $0.occlusionState.contains(.visible) }) {
        self.model = model
        self.isSeen = isSeen
        panel = OwnPanel(content: BarRoot(model: model))
        panel.title = "Maximus"
        // Above the drawings, so nothing the server draws can cover a question.
        panel.level = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 1)
        panel.isMovableByWindowBackground = true
        panel.onVoiceSwitch = { [weak model] in model?.switchVoiceAndTyping() }
        panel.onMove = { [weak self, weak model] step in
            model?.change { $0.corner = $0.corner.moved(by: step) }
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
        look()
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
        model.change { $0.corner = .nearest(to: panel.frame.midX - screen.frame.minX, in: screen.frame.width) }
        settle()
    }

    public func settle() {
        guard !dragged, let area = (panel.screen ?? NSScreen.main)?.visibleFrame else { return }
        let width = panel.frame.width
        let x =
            switch model.settings.corner {
            case .left: area.minX + 4
            case .centre: area.midX - width / 2
            case .right: area.maxX - width - 4
            }
        panel.setFrameTopLeftPoint(NSPoint(x: x, y: area.maxY))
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
        if model.live != nil {
            OverlayView(session: model.session, hasButtons: false).textSize(model.settings.textSize)
        }
    }
}

/// The drawings over the real screen. Clicks pass through. Each X is a small panel of its own, because a window either
/// takes clicks or lets them through as a whole.
@MainActor public final class ScreenOverlay {
    private let panel: OwnPanel
    private let model: AppModel
    private var buttons: [String: OwnPanel] = [:]
    private var observer: Any?
    private var placedFor = TextSize.standard

    public init(model: AppModel) {
        self.model = model
        panel = OwnPanel(content: OverlayRoot(model: model).ignoresSafeArea(), fitsContent: false)
        panel.ignoresMouseEvents = true
        panel.setAccessibilityElement(false)
        observer = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.placeAgain() } }
        watch()
    }

    private func placeAgain() {
        buttons.values.forEach { $0.orderOut(nil) }
        buttons = [:]
        update(drawings: model.live == nil ? nil : model.session.drawings)
    }

    private func watch() {
        withObservationTracking {
            let size = model.settings.textSize
            let drawings = model.live == nil ? nil : model.session.drawings
            if size != placedFor {
                placedFor = size
                placeAgain()
            } else {
                update(drawings: drawings)
            }
        } onChange: { [weak self] in
            Task { @MainActor in self?.watch() }
        }
    }

    private func update(drawings: [Drawing]?) {
        guard let drawings, let screen = NSScreen.screens.first else {
            buttons.values.forEach { $0.orderOut(nil) }
            buttons = [:]
            return panel.orderOut(nil)
        }
        panel.setFrame(screen.frame, display: true)
        panel.orderFrontRegardless()
        for (id, button) in buttons where !drawings.contains(where: { $0.id == id }) {
            button.orderOut(nil)
            buttons[id] = nil
        }
        for drawing in drawings where buttons[drawing.id] == nil {
            let corner = DrawingShape(drawing, in: screen.frame.size, scale: model.settings.textSize.scale).corner
            let session = model.session
            let button = OwnPanel(content: RemoveButton(text: drawing.words) { session.remove(drawing: drawing.id) })
            button.setFrame(
                NSRect(x: screen.frame.minX + corner.x - 10, y: screen.frame.maxY - corner.y - 10, width: 20, height: 20), display: true)
            button.orderFrontRegardless()
            buttons[drawing.id] = button
        }
    }
}
