import ApplicationServices
import Foundation
import MaximusKit

/// Puts marks on real controls, through Accessibility. Reads only: names and places, and never what a field holds.
public final class MarkFinder: MarkPlacing, @unchecked Sendable {
    /// A mark that comes later than this helps nobody.
    nonisolated static let longest: TimeInterval = 0.5
    /// An app may be busy for a moment, and then its control is not gone.
    nonisolated static let mostSilences = 4

    /// Everything is read here. Tests change their made-up screen here, too.
    let queue = DispatchQueue(label: "maximus.marks", qos: .userInteractive)
    private let screen: ControlScreen
    private let hidden: HiddenApps
    private let displays: @MainActor (Int) -> CGRect?
    // Only on the queue.
    private nonisolated(unsafe) var kept: [String: Kept] = [:]

    private struct Kept {
        var hit: MarkHit
        let area: CGRect
        var silences = 0
    }

    @MainActor init(hidden: HiddenApps, screen: ControlScreen, displays: @escaping @MainActor (Int) -> CGRect?) {
        (self.hidden, self.screen, self.displays) = (hidden, screen, displays)
    }

    @MainActor public func find(_ wish: MarkWish, reply: @escaping @MainActor (MarkPlace) -> Void) {
        guard let area = displays(wish.display) else { return reply(.gone) }
        queue.async { [self] in
            let place = findNow(wish, in: area)
            Task { @MainActor in reply(place) }
        }
    }

    @MainActor public func follow(_ ids: [String], reply: @escaping @MainActor ([String: MarkPlace]) -> Void) {
        queue.async { [self] in
            let places = followNow(ids)
            Task { @MainActor in reply(places) }
        }
    }

    @MainActor public func forget(_ ids: [String]) {
        queue.async { [self] in ids.forEach { kept[$0] = nil } }
    }

    /// Asks other apps and waits for their answers, so never call it on the main thread.
    nonisolated func findNow(_ wish: MarkWish, in area: CGRect) -> MarkPlace {
        var search = MarkSearch(
            screen: screen, area: area, hidden: hidden.now, own: ProcessInfo.processInfo.processIdentifier,
            deadline: Date().addingTimeInterval(Self.longest))
        guard let hit = search.find(wish) else { return .spot(moved: ScreenPoint(x: 0, y: 0)) }
        kept[wish.id] = Kept(hit: hit, area: area)
        // What lies behind a window that the picture did not show is not marked on top of it.
        let now = screen.panes().flatMap { try? search.place(of: hit, among: $0) }
        if let now, now != .gone { return now }
        return hit.isControl && !hit.isAway ? .control(DisplaySpace.frame(hit.shown, in: area), label: hit.label) : .spot(moved: ScreenPoint(x: 0, y: 0))
    }

    nonisolated func followNow(_ ids: [String]) -> [String: MarkPlace] {
        guard let panes = screen.panes() else { return [:] }
        var places: [String: MarkPlace] = [:]
        for id in ids {
            guard var one = kept[id] else { continue }
            let view = MarkSearch(
                screen: screen, area: one.area, hidden: hidden.now, own: ProcessInfo.processInfo.processIdentifier,
                deadline: Date().addingTimeInterval(Self.longest))
            do {
                places[id] = try view.place(of: one.hit, among: panes)
                one.silences = 0
                // Once it showed, the person knows where it is.
                if case .control = places[id] { one.hit.isAway = false }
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
