import ApplicationServices
import Foundation
import MaximusKit
import os

/// Puts marks on real controls, through Accessibility. Reads only: names and places, and never what a field holds.
public final class MarkFinder: MarkPlacing, @unchecked Sendable {
    /// A mark that comes later than this helps nobody.
    nonisolated static let longest: TimeInterval = 0.5
    /// An app may be busy for a moment, and then its control is not gone.
    nonisolated static let mostSilences = 4
    /// How long an estimate shows where nothing can be asked whether it still fits.
    nonisolated static let longestGuess: TimeInterval = 10

    /// New marks are looked for here, which can take a while in a long table.
    let looks = DispatchQueue(label: "maximus.marks.looks", qos: .userInteractive)
    /// Marks that are there follow their controls here, and never wait for a look.
    let queue = DispatchQueue(label: "maximus.marks", qos: .userInteractive)
    /// The latest look for each mark. One that was forgotten has none, and its look ends early.
    private let wanted = OSAllocatedUnfairLock(initialState: (count: 0, looks: [String: Int]()))
    private let isHeld = OSAllocatedUnfairLock(initialState: false)
    private let screen: ControlScreen
    private let hidden: HiddenApps
    private let displays: @MainActor (Int) -> CGRect?
    private let longestGuess: TimeInterval
    // Only on the queue.
    private nonisolated(unsafe) var kept: [String: Kept] = [:]
    private nonisolated(unsafe) var guesses: [String: Guess] = [:]

    private struct Kept {
        var hit: MarkHit
        let area: CGRect
        /// For a place in a page or a window that says nothing about itself: what lies there can scroll away.
        let until: Date?
        var silences = 0
    }

    /// No app says what is there, so all that can be known is the window.
    private struct Guess {
        let point: CGPoint, area: CGRect, pane: Pane?, until: Date
    }

    @MainActor init(
        hidden: HiddenApps, screen: ControlScreen, longestGuess: TimeInterval = MarkFinder.longestGuess, displays: @escaping @MainActor (Int) -> CGRect?
    ) {
        (self.hidden, self.screen, self.longestGuess, self.displays) = (hidden, screen, longestGuess, displays)
    }

    @MainActor public func find(_ wish: MarkWish, reply: @escaping @MainActor (MarkPlace) -> Void) {
        guard let area = displays(wish.display) else { return reply(.gone) }
        let look = wanted.withLock { state in
            state.count += 1
            state.looks[wish.id] = state.count
            return state.count
        }
        looks.async { [self] in
            let isWanted: @Sendable () -> Bool = { [wanted] in wanted.withLock { $0.looks[wish.id] == look } }
            let point = DisplaySpace.point(wish.point, on: area), pane = window(at: point, in: area, among: screen.panes() ?? [])
            let (place, found) = findNow(wish, in: area, isWanted: isWanted)
            // A note names nothing that could be gone, and the person may still be reading it.
            let until = wish.isForControl ? Date().addingTimeInterval(longestGuess) : .distantFuture
            // Handed over to the other queue, and not used here any more.
            nonisolated(unsafe) let hit = found
            queue.async { [self] in
                if isWanted() {
                    if let hit {
                        kept[wish.id] = Kept(hit: hit, area: area, until: hit.isInNothing ? until : nil)
                    } else {
                        guesses[wish.id] = Guess(point: point, area: area, pane: pane, until: until)
                    }
                }
                Task { @MainActor in reply(place) }
            }
        }
    }

    @MainActor public func follow(_ ids: [String], reply: @escaping @MainActor ([String: MarkPlace]) -> Void) {
        queue.async { [self] in
            let places = followNow(ids)
            Task { @MainActor in reply(places) }
        }
    }

    @MainActor public func forget(_ ids: [String]) {
        wanted.withLock { state in ids.forEach { state.looks[$0] = nil } }
        queue.async { [self] in ids.forEach { (kept[$0], guesses[$0]) = (nil, nil) } }
    }

    @MainActor public func hold(_ on: Bool) { isHeld.withLock { $0 = on } }

    /// Waits as long as a step needs the other apps.
    /// - Returns: how long that was, because the look should not lose this time.
    private nonisolated func giveWay(while isWanted: () -> Bool) -> TimeInterval {
        let began = Date()
        var hasWaited = false
        while isHeld.withLock({ $0 }), isWanted() {
            hasWaited = true
            usleep(2_000)
        }
        return hasWaited ? Date().timeIntervalSince(began) : 0
    }

    /// Asks other apps and waits for their answers, so never call it on the main thread.
    private nonisolated func findNow(_ wish: MarkWish, in area: CGRect, isWanted: @escaping () -> Bool) -> (MarkPlace, MarkHit?) {
        let estimate = MarkPlace.spot(moved: ScreenPoint(x: 0, y: 0))
        var search = MarkSearch(
            screen: screen, area: area, hidden: hidden.now, own: ProcessInfo.processInfo.processIdentifier,
            deadline: Date().addingTimeInterval(Self.longest), isWanted: isWanted, giveWay: { [self] in giveWay(while: isWanted) })
        guard isWanted(), var hit = search.find(wish) else { return (estimate, nil) }
        // What lies behind a window that the picture did not show is not marked on top of it.
        let now = screen.panes().flatMap { try? search.place(of: &hit, among: $0) }
        if let now, now != .gone { return (now, hit) }
        return (hit.isControl && !hit.isAway ? .control(DisplaySpace.frame(hit.shown, in: area), label: hit.label) : estimate, hit)
    }

    private nonisolated func window(at point: CGPoint, in area: CGRect, among panes: [Pane]) -> Pane? {
        let view = MarkSearch(screen: screen, area: area, hidden: hidden.now, own: ProcessInfo.processInfo.processIdentifier, deadline: Date())
        return view.top(at: point, among: panes.filter { !view.isHidden($0) })
    }

    /// Whether a guess is over: after a while, or because its window moved, changed its size, was closed or covered.
    private nonisolated func isOver(_ guess: Guess, among panes: [Pane]?) -> Bool {
        if guess.until < Date() { return true }
        guard let panes else { return false }
        let now = window(at: guess.point, in: guess.area, among: panes)
        return now?.number != guess.pane?.number || now?.frame != guess.pane?.frame
    }

    /// Nothing while a step reads or presses: the app under it answers one question after the other. A mark that is missing in
    /// the answer stays as it is.
    private nonisolated func followNow(_ ids: [String]) -> [String: MarkPlace] {
        let isHeld = { [isHeld] in isHeld.withLock { $0 } }
        guard !isHeld() else { return [:] }
        let known = screen.panes()
        var places: [String: MarkPlace] = [:]
        for id in ids {
            if let guess = guesses[id], isOver(guess, among: known) { (places[id], guesses[id]) = (.gone, nil) }
        }
        guard let panes = known else { return places }
        for id in ids where !isHeld() {
            guard var one = kept[id] else { continue }
            let view = MarkSearch(
                screen: screen, area: one.area, hidden: hidden.now, own: ProcessInfo.processInfo.processIdentifier,
                deadline: Date().addingTimeInterval(Self.longest))
            do {
                places[id] = one.until.map { $0 < Date() } == true ? .gone : try view.place(of: &one.hit, among: panes)
                one.silences = 0
            } catch {
                one.silences += 1
                // Without its window, nothing of it is on the screen, whatever the app says.
                if !panes.contains(where: { $0.number == one.hit.pane }) { places[id] = .covered }
                if one.silences >= Self.mostSilences { places[id] = .gone }
            }
            kept[id] = places[id] == .gone ? nil : one
        }
        return places
    }
}

extension DisplaySpace {
    static func frame(_ rect: CGRect, in display: CGRect) -> ScreenFrame {
        ScreenFrame(
            x: (rect.minX - display.minX) / display.width * 1000, y: (rect.minY - display.minY) / display.height * 1000,
            width: rect.width / display.width * 1000, height: rect.height / display.height * 1000)
    }
}
