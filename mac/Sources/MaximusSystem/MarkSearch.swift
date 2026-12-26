import ApplicationServices
import Foundation
import MaximusKit

/// Something on the screen that a mark belongs to.
struct MarkHit {
    let element: Element
    /// Whether the mark takes its frame. Otherwise it only moves along with it.
    let isControl: Bool
    let label: String
    /// What says the name: the control, or the words in it.
    let namer: Element
    /// The whole of it, and what shows.
    let frame: CGRect
    let shown: CGRect
    let pane: Int
    /// What it can be scrolled out of.
    let clips: [Element]
    /// Where the mark is, if it takes no frame.
    var point = CGPoint.zero
}

/// One look for the control that a mark is meant for: first at the point itself, and then around it.
struct MarkSearch {
    let screen: ControlScreen
    let area: CGRect
    let hidden: Set<String>
    let own: pid_t
    let deadline: Date

    /// How far from the estimate a control may be, in thousandths of the display. A model can be far off, and still have the
    /// name right. With only a part of the name, a neighbour could be taken for it.
    static let reachWhole = 200.0
    static let reachPartly = 20.0
    /// A window this close to the estimate may be the one that is meant.
    private static let besides = 60.0
    /// What a name counts, compared with the distance.
    private static let partlyCosts = 40.0
    private static let wordsCost = 20.0
    static let mostParts = 2_000
    /// A frame around half of the display shows nothing.
    private static let largest = 0.4

    private struct Candidate {
        let element: Element
        let namer: Element
        let label: String
        let frame: CGRect
        let shown: CGRect
        let pane: Pane
        let clips: [Element]
        let cost: Double
    }

    private struct Part {
        let element: Element
        var clip: CGRect
        var clips: [Element]
        /// The control that it is in, which it may give its name to.
        var holder: (element: Element, frame: CGRect, isNamed: Bool)?
    }

    private var parts = 0
    private var best: Candidate?
    /// Everything in the window counts, and not only what is near.
    private var isEverywhere = false
    private var alike = 0

    init(screen: ControlScreen, area: CGRect, hidden: Set<String>, own: pid_t, deadline: Date) {
        (self.screen, self.area, self.hidden, self.own, self.deadline) = (screen, area, hidden, own, deadline)
    }

    private func isInTime() -> Bool { Date() < deadline }

    // MARK: Looking for it

    mutating func find(_ wish: MarkWish) -> MarkHit? {
        guard screen.isAllowed(), let all = screen.panes() else { return nil }
        // The picture did not show hidden apps, so the mark is for what lies behind them.
        let panes = all.filter { !isHidden($0) }
        let point = DisplaySpace.point(wish.point, on: area)
        let here = top(at: point, among: panes)
        let hit = here.flatMap { pane in screen.at(point, process(of: pane)).map { (element: $0, pane: pane) } }
        if let hit, isHidden(hit.element) { return nil }
        if wish.isForControl {
            if let hit, let found = direct(hit.element, hit.pane, wish, panes, nameless: wish.name.isEmpty) { return found }
            if !wish.name.isEmpty {
                for pane in near(point, here, panes) where isInTime() {
                    guard let root = root(of: pane, at: point) else { continue }
                    walk(root, in: pane, wish, point, panes)
                }
                if let found = best ?? here.flatMap({ onlyOne(in: $0, wish, point, panes) }) {
                    return MarkHit(
                        element: found.element, isControl: true, label: found.label, namer: found.namer, frame: found.frame, shown: found.shown, pane: found.pane.number,
                        clips: found.clips)
                }
                if let hit, let found = direct(hit.element, hit.pane, wish, panes, nameless: true) { return found }
            }
        }
        guard let hit, let frame = try? hit.element.frame() else { return nil }
        let around = (try? clips(of: hit.element)) ?? []
        return MarkHit(element: hit.element, isControl: false, label: "", namer: hit.element, frame: frame, shown: frame, pane: hit.pane.number, clips: around, point: point)
    }

    /// The estimate is far off sometimes. If only one control in the whole window has exactly this name, it is meant.
    private mutating func onlyOne(in pane: Pane, _ wish: MarkWish, _ point: CGPoint, _ panes: [Pane]) -> Candidate? {
        guard let root = root(of: pane, at: point) else { return nil }
        (isEverywhere, alike, parts) = (true, 0, 0)
        walk(root, in: pane, wish, point, panes)
        // Without the whole window, there may be another one.
        return alike == 1 && parts < Self.mostParts && isInTime() ? best : nil
    }

    /// What lies at the point itself, if its name fits.
    /// - Parameter nameless: takes also one without any name.
    private func direct(_ element: Element, _ pane: Pane, _ wish: MarkWish, _ panes: [Pane], nameless: Bool) -> MarkHit? {
        // What is inside a field is what somebody typed.
        var next: Element? = field(around: element) ?? element
        for _ in 0..<6 {
            guard let one = next, let role = try? one.read(kAXRoleAttribute) as? String, !Self.containers.contains(role) else { return nil }
            let label = Self.name(one, role)
            let isControl = Self.isControl(role)
            let fits = NameFit.of(label, in: wish.name)
            let isNameless = isControl && nameless && (wish.name.isEmpty || label.isEmpty)
            // The words in a button are not the button.
            let isPart = Roles.parts.contains(role) && one.control.node.id != one.node.id
            if !isPart, fits == .whole || isNameless, let hit = whole(one, label, pane, panes) { return hit }
            if isControl, !isNameless { return nil }
            next = one.element(kAXParentAttribute)
        }
        return nil
    }

    private func field(around element: Element) -> Element? {
        var next: Element? = element
        for _ in 0..<12 {
            guard let one = next, !Self.windows.contains(one.role) else { return nil }
            if Self.fields.contains(one.role) { return one }
            next = one.element(kAXParentAttribute)
        }
        return nil
    }

    private func whole(_ element: Element, _ label: String, _ pane: Pane, _ panes: [Pane]) -> MarkHit? {
        guard let frame = try? element.frame(), isSmall(frame), let clips = try? clips(of: element) else { return nil }
        guard let shown = visible(frame, clips, pane, panes) else { return nil }
        return MarkHit(element: element, isControl: true, label: label, namer: element, frame: frame, shown: shown, pane: pane.number, clips: clips)
    }

    private func isSmall(_ frame: CGRect) -> Bool { frame.width >= 3 && frame.height >= 3 && frame.area <= area.area * Self.largest }

    private func clips(of element: Element) throws -> [Element] {
        var found: [Element] = []
        var next = try element.read(kAXParentAttribute) as? Element
        for _ in 0..<40 {
            guard let one = next, let role = try one.read(kAXRoleAttribute) as? String, !Self.windows.contains(role) else { return found }
            if Self.scrolls.contains(role) { found.append(one) }
            next = try one.read(kAXParentAttribute) as? Element
        }
        return found
    }

    // MARK: Around the point

    private static let windows: Set<String> = ["AXWindow", "AXSheet", "AXPopover", "AXDrawer", "AXMenu", "AXMenuBar", "AXApplication"]
    private static let containers: Set<String> = windows.union(["AXWebArea", "AXScrollArea", "AXSplitGroup", "AXTabGroup", "AXToolbar"])
    private static let scrolls: Set<String> = ["AXScrollArea", "AXWebArea"]
    private static let fields: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox"]
    private static let controls: Set<String> = fields.union(Roles.pressable).union([
        "AXSlider", "AXIncrementor", "AXColorWell", "AXDateField", "AXMenuBarItem", "AXDockItem", "AXSwitch", "AXToggle", "AXSegmentedControl",
    ])
    /// What is inside shows only while it is open, and then in a window of its own.
    private static let openers: Set<String> = ["AXPopUpButton", "AXMenuButton", "AXMenuBarItem", "AXMenuItem"]
    private static let names = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXPositionAttribute, kAXSizeAttribute, kAXChildrenAttribute, kAXTitleAttribute,
        kAXDescriptionAttribute, kAXTitleUIElementAttribute, kAXPlaceholderValueAttribute, kAXHelpAttribute,
    ]

    private static func isControl(_ role: String) -> Bool { controls.contains(role) }

    /// Never what a field holds.
    private static func name(_ element: Element, _ role: String) -> String {
        if fields.contains(role) {
            let title = element.string(kAXTitleAttribute) ?? element.string(kAXDescriptionAttribute)
            let words = element.element(kAXTitleUIElementAttribute).flatMap { $0.role == "AXStaticText" ? $0.string(kAXValueAttribute) : nil }
            return title ?? words ?? element.string(kAXPlaceholderValueAttribute) ?? ""
        }
        if role == "AXImage" { return element.string(kAXTitleAttribute) ?? element.string(kAXDescriptionAttribute) ?? "" }
        return element.label
    }

    private mutating func walk(_ root: Element, in pane: Pane, _ wish: MarkWish, _ point: CGPoint, _ panes: [Pane]) {
        let far = CGSize(width: Self.reachWhole / 1000 * area.width, height: Self.reachWhole / 1000 * area.height)
        let region = CGRect(x: point.x - far.width, y: point.y - far.height, width: far.width * 2, height: far.height * 2)
        var waiting = [Part(element: root, clip: pane.frame.intersection(area), clips: [])]
        // Level by level, so that a long list does not use up the time for everything beside it.
        while !waiting.isEmpty {
            var inside: [Part] = []
            for part in waiting {
                guard parts < Self.mostParts, isInTime() else { return }
                parts += 1
                inside += look(at: part, wish, region, pane, panes)
            }
            waiting = inside
        }
    }

    private mutating func look(at part: Part, _ wish: MarkWish, _ region: CGRect, _ pane: Pane, _ panes: [Pane]) -> [Part] {
        let element = part.element.asked(Self.names)
        guard !isHidden(element), let role = try? element.read(kAXRoleAttribute) as? String else { return [] }
        let frame = try? element.frame()
        var next = part
        if let frame, frame.width > 0, frame.height > 0 {
            // A thing without a place can still hold some that have one.
            guard isEverywhere || frame.intersects(region), frame.intersects(part.clip) || Self.windows.contains(role) else { return [] }
        }
        let label = Self.name(element, role)
        if let frame { consider(element, role, label, frame, part, wish, pane, panes) }
        if Self.isControl(role), let frame, isSmall(frame) { next.holder = (element, frame, !label.isEmpty) }
        if Self.scrolls.contains(role), let frame {
            next.clip = part.clip.intersection(frame)
            next.clips.append(element)
        }
        guard role != "AXStaticText", !Self.fields.contains(role), !Self.openers.contains(role) else { return [] }
        return element.children.map { Part(element: $0, clip: next.clip, clips: next.clips, holder: next.holder) }
    }

    private mutating func consider(
        _ element: Element, _ role: String, _ label: String, _ frame: CGRect, _ part: Part, _ wish: MarkWish, _ pane: Pane, _ panes: [Pane]
    ) {
        let isWords = Roles.parts.contains(role) || role == "AXHeading"
        guard isWords || Self.isControl(role) else { return }
        let fit = NameFit.of(label, in: wish.name)
        guard fit != .no, fit == .whole || !isEverywhere && (!isWords || part.holder != nil) else { return }
        let namer = element
        var (element, frame, cost) = (element, frame, isWords ? Self.wordsCost : 0)
        // Words in a control without a name are its name.
        if isWords, let holder = part.holder {
            guard !holder.isNamed else { return }
            (element, frame, cost) = (holder.element, holder.frame, 0)
        }
        let shown = frame.intersection(part.clip)
        guard isSmall(frame), !shown.isNull, isSmall(shown) else { return }
        let distance = distance(from: wish.point, to: DisplaySpace.frame(shown, in: area))
        guard isEverywhere || distance <= (fit == .whole ? Self.reachWhole : Self.reachPartly) else { return }
        cost += distance + (fit == .whole ? 0 : Self.partlyCosts)
        if !isEverywhere, let best, best.cost <= cost { return }
        guard isInFront(element, at: shown.middle, pane, panes) else { return }
        alike += 1
        best = Candidate(element: element, namer: namer, label: label, frame: frame, shown: shown, pane: pane, clips: part.clips, cost: cost)
    }

    /// To the nearest edge, and a little for the middle, so that the nearer of two wins also inside of both.
    private func distance(from point: ScreenPoint, to frame: ScreenFrame) -> Double {
        let dx = max(frame.x - point.x, 0, point.x - frame.x - frame.width), dy = max(frame.y - point.y, 0, point.y - frame.y - frame.height)
        return hypot(dx, dy) + hypot(frame.middle.x - point.x, frame.middle.y - point.y) / 100
    }

    // MARK: Windows

    private func process(of pane: Pane) -> pid_t? {
        pane.isMenuBar ? screen.menuBarApp() : pane.layer == Pane.statusLayer ? nil : pane.process
    }

    /// The first window there that is not Maximus's own. What macOS draws behind everything counts as nothing.
    /// - Parameter countsOwn: also its settings, which can lie over a mark. Its bar and its drawings are never in the way.
    private func top(at point: CGPoint, among panes: [Pane], countsOwn: Bool = false) -> Pane? {
        panes.first { pane in
            guard pane.process != own || pane.isMenuBar || countsOwn && pane.layer == 0, !pane.isBackground, !pane.isSystem || pane.isMenuBar, pane.frame.contains(point) else { return false }
            // Its window is as large as the display, and only the strip with the icons is really there.
            return !pane.isDock || isOnDock(point, pane)
        }
    }

    private func isOnDock(_ point: CGPoint, _ dock: Pane) -> Bool {
        guard let hit = screen.at(point, dock.process), let role = try? hit.read(kAXRoleAttribute) as? String else { return false }
        return ["AXDockItem", "AXList"].contains(role)
    }

    /// An estimate beside a window can be meant for something in it.
    private func near(_ point: CGPoint, _ here: Pane?, _ panes: [Pane]) -> [Pane] {
        let close = CGRect(origin: point, size: .zero).insetBy(dx: -Self.besides / 1000 * area.width, dy: -Self.besides / 1000 * area.height)
        let others = panes.filter { pane in
            pane.process != own && pane != here && !pane.isBackground && !pane.isDock && (!pane.isSystem || pane.isMenuBar) && pane.frame.intersects(close)
        }
        return [here].compactMap { $0 } + others.prefix(3)
    }

    private func root(of pane: Pane, at point: CGPoint) -> Element? {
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

    private func isHidden(_ pane: Pane) -> Bool { pane.bundle.map(hidden.contains) ?? false }

    private func isHidden(_ element: Element) -> Bool {
        guard !hidden.isEmpty else { return false }
        return element.node.owner?.bundle.map(hidden.contains) ?? false
    }

    // MARK: Whether it shows

    private func visible(_ frame: CGRect, _ clips: [Element], _ pane: Pane, _ panes: [Pane]) -> CGRect? {
        var shown = frame.intersection(area).intersection(pane.isDock ? area : pane.frame)
        for clip in clips { if let frame = try? clip.frame() { shown = shown.intersection(frame) } }
        guard !shown.isNull, shown.width >= 3, shown.height >= 3 else { return nil }
        return shown
    }

    /// Whether this is what somebody sees at that point. Another part of the same window can lie over it.
    private func isInFront(_ element: Element, at point: CGPoint, _ pane: Pane, _ panes: [Pane]) -> Bool {
        guard top(at: point, among: panes, countsOwn: true)?.number == pane.number else { return false }
        guard let hit = screen.at(point, process(of: pane)) else { return true }
        return isInside(hit, element) || isInside(element, hit)
    }

    private func isInside(_ one: Element, _ other: Element) -> Bool {
        var next: Element? = one
        for _ in 0..<12 {
            guard let element = next else { return false }
            if element.node.id == other.node.id { return true }
            next = element.element(kAXParentAttribute)
        }
        return false
    }

    /// Where something is now that was found before.
    func place(of hit: MarkHit, among panes: [Pane]) throws -> MarkPlace {
        // The person can hide an app at any time.
        if isHidden(hit.element) { return .gone }
        guard let frame = try hit.element.frame() else { throw NoAnswer() }
        // Lists and pages use the same part again for something else.
        if hit.isControl {
            guard let role = try hit.namer.read(kAXRoleAttribute) as? String else { throw NoAnswer() }
            let label = Self.name(hit.namer, role)
            if !label.isEmpty, !hit.label.isEmpty, NameFit.of(label, in: hit.label) != .whole { return .gone }
        }
        guard let pane = panes.first(where: { $0.number == hit.pane }) else { return .covered }
        guard let shown = visible(frame, hit.clips, pane, panes) else { return .covered }
        // Something large can be covered in its middle, and not where the mark is.
        let point = CGPoint(x: hit.point.x + frame.minX - hit.frame.minX, y: hit.point.y + frame.minY - hit.frame.minY)
        guard hit.isControl || shown.contains(point), isInFront(hit.element, at: hit.isControl ? shown.middle : point, pane, panes) else { return .covered }
        if hit.isControl { return .control(DisplaySpace.frame(shown, in: area), label: hit.label) }
        let moved = DisplaySpace.frame(frame, in: area), before = DisplaySpace.frame(hit.frame, in: area)
        return .spot(moved: ScreenPoint(x: moved.x - before.x, y: moved.y - before.y))
    }
}
