import ApplicationServices
import Foundation
import MaximusKit

/// Which window something is in, and whether anybody can see it there.
extension MarkSearch {
    func process(of pane: Pane) -> pid_t? {
        pane.isMenuBar ? screen.menuBarApp() : pane.layer == Pane.statusLayer ? nil : pane.process
    }

    /// The first window there that is not Maximus's own. What macOS draws behind everything counts as nothing.
    /// - Parameter countsOwn: also its settings, which can lie over a mark. Its bar and its drawings are never in the way.
    func top(at point: CGPoint, among panes: [Pane], countsOwn: Bool = false) -> Pane? {
        panes.first { pane in
            guard isReal(pane, countsOwn: countsOwn), pane.frame.contains(point) else { return false }
            // Its window is as large as the display, and only the strip with the icons is really there.
            return !pane.isDock || isOnDock(point, pane)
        }
    }

    private func isReal(_ pane: Pane, countsOwn: Bool) -> Bool {
        (pane.process != own || pane.isMenuBar || countsOwn && pane.layer == 0) && !pane.isBackground && (!pane.isSystem || pane.isMenuBar)
    }

    private func isOnDock(_ point: CGPoint, _ dock: Pane) -> Bool {
        guard let hit = screen.at(point, dock.process), let role = try? hit.read(kAXRoleAttribute) as? String else { return false }
        return ["AXDockItem", "AXList"].contains(role)
    }

    /// An estimate beside a window can be meant for something in it.
    func near(_ point: CGPoint, _ here: Pane?, _ panes: [Pane]) -> [Pane] {
        let close = CGRect(origin: point, size: .zero).insetBy(dx: -Self.besides / 1000 * area.width, dy: -Self.besides / 1000 * area.height)
        let others = panes.filter { pane in
            pane.process != own && pane != here && !pane.isBackground && !pane.isDock && (!pane.isSystem || pane.isMenuBar) && pane.frame.intersects(close)
        }
        return [here].compactMap { $0 } + others.prefix(3)
    }

    func root(of pane: Pane, at point: CGPoint) -> Element? {
        if pane.isMenuBar { return screen.menuBarApp().flatMap { $0 == own ? nil : screen.app($0).element(kAXMenuBarAttribute) } }
        let app = screen.app(pane.process)
        if pane.isDock { return app.children.first { $0.role == "AXList" } }
        let windows = app.value(kAXWindowsAttribute) as? [Element] ?? []
        if let window = windows.first(where: { (try? $0.frame())?.isNearly(pane.frame, within: 2) == true }) { return window }
        // An open menu, or a window that its app does not list.
        let inside = pane.frame.contains(point) ? point : pane.frame.middle
        var next = screen.at(inside, process(of: pane))
        for _ in 0..<40 {
            guard let one = next else { return nil }
            if Self.windows.contains(one.role) { return one }
            next = one.element(kAXParentAttribute)
        }
        return nil
    }

    func isHidden(_ pane: Pane) -> Bool { pane.bundle.map(hidden.contains) ?? false }

    func isHidden(_ element: Element) -> Bool {
        guard !hidden.isEmpty else { return false }
        return element.node.owner?.bundle.map(hidden.contains) ?? false
    }

    // MARK: Whether it shows

    func visible(_ frame: CGRect, _ clips: [Element], _ pane: Pane) -> CGRect? {
        let shown = frame.intersection(view(clips, pane))
        guard !shown.isNull, shown.width >= 3, shown.height >= 3 else { return nil }
        return shown
    }

    /// The largest part that no other window lies on. Nothing if that is only a small rest.
    private func uncovered(_ shown: CGRect, _ pane: Pane, _ panes: [Pane]) -> CGRect? {
        var left = shown
        for front in panes.prefix(while: { $0.number != pane.number }) where !front.isDock && isReal(front, countsOwn: true) {
            let both = front.frame.intersection(left)
            guard !both.isNull, both.area > 0 else { continue }
            left = [
                CGRect(x: left.minX, y: left.minY, width: both.minX - left.minX, height: left.height),
                CGRect(x: both.maxX, y: left.minY, width: left.maxX - both.maxX, height: left.height),
                CGRect(x: left.minX, y: left.minY, width: left.width, height: both.minY - left.minY),
                CGRect(x: left.minX, y: both.maxY, width: left.width, height: left.maxY - both.maxY),
            ].max { $0.area < $1.area } ?? .zero
        }
        return left.width >= 3 && left.height >= 3 && left.area * 4 >= shown.area ? left : nil
    }

    /// What shows of the place that something is in.
    private func view(_ clips: [Element], _ pane: Pane) -> CGRect {
        var view = area.intersection(pane.isDock ? area : pane.frame)
        for clip in clips { if let frame = try? clip.frame() { view = view.intersection(frame) } }
        return view
    }

    static func side(of frame: CGRect, from view: CGRect) -> MarkSide {
        frame.midY >= view.maxY ? .down : frame.midY <= view.minY ? .up : frame.midX >= view.maxX ? .right : .left
    }

    /// Closed drawers and links for screen readers lie beside a page, and no scrolling brings them. Without a scroll bar that
    /// says more, only the way down is certain.
    func canScroll(_ clips: [Element], to side: MarkSide) -> Bool {
        guard !clips.isEmpty else { return false }
        let isUpright = side == .up || side == .down
        let bars = clips.compactMap { $0.element(isUpright ? kAXVerticalScrollBarAttribute : kAXHorizontalScrollBarAttribute) }
        let places = bars.compactMap { ($0.value(kAXValueAttribute) as? NSNumber)?.doubleValue }
        guard !places.isEmpty else { return side == .down }
        return places.contains { side == .up || side == .left ? $0 > 0.001 : $0 < 0.999 }
    }

    /// Where the way to something begins that has to be scrolled to.
    private func away(_ frame: CGRect, _ hit: MarkHit, _ pane: Pane, _ panes: [Pane]) -> MarkPlace? {
        let view = view(hit.clips, pane), inside = view.insetBy(dx: 12, dy: 12)
        guard let list = hit.clips.first, !view.isNull, !inside.isNull, inside.width > 0, inside.height > 0 else { return nil }
        let side = Self.side(of: frame, from: view)
        let near = CGPoint(x: min(max(frame.midX, inside.minX), inside.maxX), y: min(max(frame.midY, inside.minY), inside.maxY))
        guard isInFront(list, at: near, pane, panes, depth: 40) else { return nil }
        let edge = switch side {
        case .up: CGPoint(x: near.x, y: view.minY)
        case .down: CGPoint(x: near.x, y: view.maxY)
        case .left: CGPoint(x: view.minX, y: near.y)
        case .right: CGPoint(x: view.maxX, y: near.y)
        }
        return .away(DisplaySpace.point(edge, in: area), side)
    }

    /// Whether this is what somebody sees at that point. Another part of the same window can lie over it.
    func isInFront(_ element: Element, at point: CGPoint, _ pane: Pane, _ panes: [Pane], depth: Int = 12) -> Bool {
        guard top(at: point, among: panes, countsOwn: true)?.number == pane.number else { return false }
        guard let hit = screen.at(point, process(of: pane)) else { return true }
        return isInside(hit, element, depth) || isInside(element, hit, depth)
    }

    private func isInside(_ one: Element, _ other: Element, _ depth: Int) -> Bool {
        var next: Element? = one
        for _ in 0..<depth {
            guard let element = next else { return false }
            if element.node.id == other.node.id { return true }
            next = element.element(kAXParentAttribute)
        }
        return false
    }

    /// Where something is now that was found before. The hit learns where its words are now, and that it was seen.
    func place(of hit: inout MarkHit, among panes: [Pane]) throws -> MarkPlace {
        // The person can hide an app at any time.
        if isHidden(hit.element) { return .gone }
        guard var frame = try hit.element.frame() else { throw NoAnswer() }
        // Lists and pages use the same part again for something else.
        if let typed = hit.typed {
            guard try typed.words.now(in: typed.field) == .here(typed.words) else { return .gone }
        }
        if let words = hit.words {
            // Somebody writes in a field. Any other text is a new one if it changes, such as the next row of a list.
            let isWritten = hit.element.role != "AXStaticText"
            switch try words.now(in: hit.element) {
            case .gone: return .gone
            case .here(let now) where !isWritten && now != words: return .gone
            case .unseen: return .covered
            case .here(let now):
                hit.words = now
                // An app that does not say where they are does so for words that do not show.
                guard let place = try now.frame(in: hit.element) else { return .covered }
                frame = place.intersection(frame)
            }
        } else if hit.isControl {
            guard let role = try hit.namer.read(kAXRoleAttribute) as? String else { throw NoAnswer() }
            let named = Self.name(hit.namer, role), label = named.isEmpty ? hit.namer.string(kAXHelpAttribute) ?? "" : named
            // A row that a list uses again, or an app that does not answer. The first stays like that.
            if label.isEmpty, !hit.label.isEmpty { throw NoAnswer() }
            // The full names, because "Copy Link" can become "Copy Image".
            if !hit.label.isEmpty, label != hit.label { return .gone }
        }
        guard let pane = panes.first(where: { $0.number == hit.pane }) else { return .covered }
        guard let inside = visible(frame, hit.clips, pane) else { return hit.isAway ? away(frame, hit, pane, panes) ?? .covered : .covered }
        guard let shown = hit.isControl ? uncovered(inside, pane, panes) : inside else { return .covered }
        // Something large can be covered in its middle, and not where the mark is.
        let point = CGPoint(x: hit.point.x + frame.minX - hit.frame.minX, y: hit.point.y + frame.minY - hit.frame.minY)
        guard hit.isControl || shown.contains(point), isInFront(hit.element, at: hit.isControl ? shown.middle : point, pane, panes) else { return .covered }
        // Once most of it showed, the person knows where it is.
        if shown.area * 2 >= frame.area { hit.isAway = false }
        if hit.isControl { return .control(DisplaySpace.frame(shown, in: area), label: hit.label) }
        let moved = DisplaySpace.frame(frame, in: area), before = DisplaySpace.frame(hit.frame, in: area)
        return .spot(moved: ScreenPoint(x: moved.x - before.x, y: moved.y - before.y))
    }
}
