import CoreGraphics
import Foundation
import MaximusKit

/// Keeps the pictures on the display that matters: see ``DisplayFollow``. It only looks at where windows and the pointer
/// are, never at what they show.
@MainActor public final class DisplayWatch {
    private let clock: any SessionClock
    private let displays: @MainActor () -> DisplayList
    private var follow = DisplayFollow()
    /// The number of the display that the pictures show.
    public private(set) var shown = 1
    /// Called with the new number whenever the pictures have to show another display.
    public var onTurn: ((Int) -> Void)?

    /// The windows on the screen, front to back.
    private let panes: @MainActor () -> [Pane]?
    private var looksSoon = false
    /// A window that was pressed or brought forward takes a moment to get to its place.
    static let settleMs: UInt64 = 300

    /// For the real displays and windows.
    public convenience init(clock: any SessionClock) { self.init(clock: clock, displays: { .real }) }

    init(clock: any SessionClock, displays: @escaping @MainActor () -> DisplayList, panes: @escaping @MainActor () -> [Pane]? = { Pane.onScreen() }) {
        (self.clock, self.displays, self.panes) = (clock, displays, panes)
    }

    /// Another app came forward, or the person pressed something: the window in front may be another one, or elsewhere.
    public func frontChanged() {
        guard !looksSoon else { return }
        looksSoon = true
        clock.at(clock.nowMs + Self.settleMs) { [weak self] in
            guard let self else { return }
            looksSoon = false
            front(panes().flatMap { Pane.front(in: $0, own: ProcessInfo.processInfo.processIdentifier) }?.frame)
        }
    }

    /// What the system calls the display that is shown. Nothing if it is gone.
    public var id: UInt32? { displays().id(shown) }

    private var window: CGRect?

    /// Which part of a display the window in front covers. Nothing if it is on another one, or if nobody knows.
    public func frontPart(on display: Int) -> ScreenPart? { window.flatMap { displays().part($0, of: display) } }

    /// Where the window in front is, in the points of the whole desktop. Nothing if nobody knows.
    public func front(_ window: CGRect?) {
        self.window = window
        follow.front(on: window.flatMap(displays().number(holding:)), at: clock.nowMs)
        look()
    }

    /// Where the person's pointer is. Nothing if that must not be known.
    public func pointer(at point: CGPoint?) {
        follow.pointer(on: point.flatMap(displays().number(at:)), at: clock.nowMs)
        look()
        lookLater(DisplayFollow.restMs)
    }

    /// A step is about to be carried out on this display.
    public func step(on display: Int) {
        guard displays().bounds(display) != nil else { return }
        follow.step(on: display, at: clock.nowMs)
        look()
        lookLater(DisplayFollow.stepMs)
    }

    /// Also when a display came or went.
    public func look() {
        let choice = follow.choice(at: clock.nowMs, count: displays().count)
        guard choice != shown else { return }
        shown = choice
        onTurn?(choice)
    }

    private func lookLater(_ ms: UInt64) {
        clock.at(clock.nowMs + ms) { [weak self] in self?.look() }
    }
}

extension DisplayList {
    /// The displays that are in use now. A display that only mirrors another one is not among them.
    public static var real: DisplayList {
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(0, nil, &count) == .success, count > 0 else { return DisplayList([], main: CGMainDisplayID()) }
        var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
        guard CGGetActiveDisplayList(count, &ids, &count) == .success else { return DisplayList([], main: CGMainDisplayID()) }
        return DisplayList(ids.prefix(Int(count)).map { One(id: $0, bounds: CGDisplayBounds($0)) }, main: CGMainDisplayID())
    }
}

extension Pane {
    /// The window in front, from a list that runs front to back. Maximus's own windows are in front of everything, and are
    /// not what the person works in.
    static func front(in panes: [Pane], own: pid_t) -> Pane? {
        panes.first { $0.isWindow && $0.layer == 0 && $0.process != own }
    }
}
