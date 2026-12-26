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
    /// What it can be scrolled out of, the nearest one first.
    let clips: [Element]
    /// Where the mark is, if it takes no frame.
    var point = CGPoint.zero
    /// Only these words of it are marked.
    var words: MarkWords?
    /// A field in a cell, and the words in it that name the cell.
    var typed: (field: Element, words: MarkWords)?
    /// Nobody could see it yet, because it has to be scrolled to first.
    var isAway = false
    /// Only a page, a list or a window is there, which says nothing about the place in it.
    var isInNothing: Bool { !isControl && MarkSearch.containers.contains(element.role) }
}

/// One look for the control that a mark is meant for: first at the point itself, and then around it.
struct MarkSearch {
    let screen: ControlScreen
    let area: CGRect
    let hidden: Set<String>
    let own: pid_t
    /// For a look around the estimate, and for the whole window if nothing is there.
    private(set) var deadline: Date
    /// The estimate shows meanwhile. A table with a few hundred cells can need more than a second.
    static let longestEverywhere: TimeInterval = 2.5
    /// The mark may be over before it was found.
    private let isWanted: () -> Bool
    /// Waits while something more important needs the other apps, and says how long that was.
    private let giveWay: () -> TimeInterval

    /// How far from the estimate a control may be, in thousandths of the display. A model can be far off, and still have the
    /// name right. With only a part of the name, a neighbour could be taken for it.
    static let reachWhole = 200.0
    static let reachPartly = 20.0
    /// A picture up to this part of the display is meant as a whole. In a larger one, it is something in the picture.
    private static let largestPicture = 0.03
    /// A window this close to the estimate may be the one that is meant.
    static let besides = 60.0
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
        var words: MarkWords?
        var typed: (field: Element, words: MarkWords)?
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
    /// Different things there with the name.
    private var alike: [Candidate] = []
    /// What has the name, and has to be scrolled to first.
    private var away: [Candidate] = []
    private var terms: [String] = []

    init(
        screen: ControlScreen, area: CGRect, hidden: Set<String>, own: pid_t, deadline: Date, isWanted: @escaping () -> Bool = { true },
        giveWay: @escaping () -> TimeInterval = { 0 }
    ) {
        (self.screen, self.area, self.hidden, self.own, self.deadline) = (screen, area, hidden, own, deadline)
        (self.isWanted, self.giveWay) = (isWanted, giveWay)
    }

    private func isInTime() -> Bool { Date() < deadline && isWanted() }

    // MARK: Looking for it

    mutating func find(_ wish: MarkWish) -> MarkHit? {
        deadline.addTimeInterval(giveWay())
        guard screen.isAllowed(), let all = screen.panes() else { return nil }
        // The picture did not show hidden apps, so the mark is for what lies behind them.
        let panes = all.filter { !isHidden($0) }
        let point = DisplaySpace.point(wish.point, on: area)
        let here = top(at: point, among: panes)
        let hit = here.flatMap { pane in screen.at(point, process(of: pane)).map { (element: $0, pane: pane) } }
        if let hit, isHidden(hit.element) { return nil }
        if wish.isForControl {
            terms = MarkWords.terms(wish.name)
            if let hit, let found = direct(hit.element, hit.pane, wish, panes, nameless: wish.name.isEmpty) { return found }
            if !wish.name.isEmpty {
                for pane in near(point, here, panes) where isInTime() {
                    guard let root = root(of: pane, at: point) else { continue }
                    walk(root, in: pane, wish, point, panes)
                }
                if let found = nearest(or: here, wish, point, panes) { return row(of: Self.hit(found), wish, panes) }
                if let hit, let found = direct(hit.element, hit.pane, wish, panes, nameless: true) { return found }
                if away.count == 1, let found = away.first { return Self.hit(found, isAway: true) }
                if let hit, let found = picture(hit.element, hit.pane, wish, panes) { return found }
            }
        }
        guard let hit, let frame = try? hit.element.frame() else { return nil }
        let around = (try? clips(of: hit.element)) ?? []
        return MarkHit(element: hit.element, isControl: false, label: "", namer: hit.element, frame: frame, shown: frame, pane: hit.pane.number, clips: around, point: point)
    }

    /// What was found around the estimate, or else the only one with that name in the window. A word in some text counts less
    /// than a control with exactly that name, unless the estimate is right at the word.
    private mutating func nearest(or pane: Pane?, _ wish: MarkWish, _ point: CGPoint, _ panes: [Pane]) -> Candidate? {
        let near = best
        if let near, near.words == nil || near.cost <= Self.wordsCost + Self.reachPartly { return near }
        best = nil
        return pane.flatMap { onlyOne(in: $0, wish, point, panes) } ?? near
    }

    /// It is kept and asked again later, so none of the answers from the look around may stay with it.
    private static func hit(_ found: Candidate, isAway: Bool = false) -> MarkHit {
        MarkHit(
            element: found.element.live, isControl: true, label: found.label, namer: found.namer.live, frame: found.frame, shown: found.shown,
            pane: found.pane.number, clips: found.clips.map(\.live), words: found.words, typed: found.typed.map { ($0.field.live, $0.words) }, isAway: isAway)
    }

    /// A cell says the name of its row. The whole row is meant if the mark is about as wide, or says so.
    private func row(of hit: MarkHit, _ wish: MarkWish, _ panes: [Pane]) -> MarkHit {
        guard hit.words == nil, hit.element.role == "AXCell", let row = try? hit.element.row(), row.node.id != hit.element.node.id,
            let frame = try? row.frame(), isSmall(frame), let pane = panes.first(where: { $0.number == hit.pane })
        else { return hit }
        let width = wish.size.map { $0.x / 1000 * area.width }
        let isMeant = width.map { abs($0 - frame.width) < abs($0 - hit.frame.width) } ?? NameFit.saysRow(wish.name)
        guard isMeant, let shown = visible(frame, hit.clips, pane) else { return hit }
        return MarkHit(element: row, isControl: true, label: hit.label, namer: hit.namer, frame: frame, shown: shown, pane: hit.pane, clips: hit.clips, typed: hit.typed)
    }

    /// Few pictures have a name that says what is on them.
    private func picture(_ element: Element, _ pane: Pane, _ wish: MarkWish, _ panes: [Pane]) -> MarkHit? {
        guard Self.isPicture(element), Self.name(element, element.role).isEmpty, let hit = whole(element, "", pane) else { return nil }
        guard let size = wish.size else { return hit.frame.area <= area.area * Self.largestPicture ? hit : nil }
        let point = DisplaySpace.point(wish.point, on: area)
        let (width, height) = (size.x / 1000 * area.width, size.y / 1000 * area.height)
        let drawn = CGRect(x: point.x - width / 2, y: point.y - height / 2, width: width, height: height)
        let both = drawn.intersection(hit.frame).area
        return both * 2 >= drawn.area + hit.frame.area - both ? hit : nil
    }

    /// macOS does not know what a picture is that nobody described.
    private static func isPicture(_ element: Element) -> Bool {
        element.role == "AXImage" || element.role == "AXUnknown" && element.children.isEmpty
    }

    /// The estimate is far off sometimes. If only one control in the whole window has exactly this name, it is meant.
    private mutating func onlyOne(in pane: Pane, _ wish: MarkWish, _ point: CGPoint, _ panes: [Pane]) -> Candidate? {
        guard let root = root(of: pane, at: point) else { return nil }
        (isEverywhere, alike, parts, away) = (true, [], 0, [])
        // The estimate shows meanwhile, and it is far from anything with the name.
        deadline = max(deadline, Date().addingTimeInterval(Self.longestEverywhere))
        walk(root, in: pane, wish, point, panes)
        // Without the whole window, there may be another one.
        guard parts < Self.mostParts, isInTime() else {
            away = []
            return nil
        }
        if !alike.isEmpty { away = [] }
        return alike.count == 1 ? alike.first : nil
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
            if !isPart, fits == .whole || isNameless, let hit = whole(Self.words(of: one, role, label), label, pane) { return row(of: hit, wish, panes) }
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

    private func whole(_ element: Element, _ label: String, _ pane: Pane) -> MarkHit? {
        guard let frame = try? element.frame(), isSmall(frame), let clips = try? clips(of: element) else { return nil }
        guard let shown = visible(frame, clips, pane) else { return nil }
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

    static let windows: Set<String> = ["AXWindow", "AXSheet", "AXPopover", "AXDrawer", "AXMenu", "AXMenuBar", "AXApplication"]
    static let containers: Set<String> = windows.union(["AXWebArea", "AXScrollArea", "AXSplitGroup", "AXTabGroup", "AXToolbar"])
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

    /// They can hold a text and not only a name.
    private static let texts: Set<String> = ["AXCell", "AXRow", "AXLink"]
    private static let fewWords = 8

    private static func isControl(_ role: String) -> Bool { controls.contains(role) }

    /// A heading is as wide as its page, and its words are not.
    private static func words(of element: Element, _ role: String, _ label: String) -> Element {
        guard role == "AXHeading" else { return element }
        return element.children.first { $0.role == "AXStaticText" && $0.string(kAXValueAttribute) == label } ?? element
    }

    /// Never what a field holds.
    static func name(_ element: Element, _ role: String) -> String {
        if fields.contains(role) {
            let title = element.string(kAXTitleAttribute) ?? element.string(kAXDescriptionAttribute)
            let words = element.element(kAXTitleUIElementAttribute).flatMap { $0.role == "AXStaticText" ? $0.string(kAXValueAttribute) : nil }
            return title ?? words ?? element.string(kAXPlaceholderValueAttribute) ?? ""
        }
        if role == "AXImage" { return element.string(kAXTitleAttribute) ?? element.string(kAXDescriptionAttribute) ?? "" }
        return element.label
    }

    /// Without the words inside, which are looked at on their own. A long table has thousands of cells, and each question counts.
    private static func ownName(_ element: Element, _ role: String) -> String? {
        if fields.contains(role) || role == "AXImage" || role == "AXStaticText" {
            let name = name(element, role)
            return name.isEmpty ? nil : name
        }
        return element.string(kAXTitleAttribute) ?? element.string(kAXDescriptionAttribute) ?? element.element(kAXTitleUIElementAttribute)?.string(kAXValueAttribute)
    }

    private mutating func walk(_ root: Element, in pane: Pane, _ wish: MarkWish, _ point: CGPoint, _ panes: [Pane]) {
        let far = CGSize(width: Self.reachWhole / 1000 * area.width, height: Self.reachWhole / 1000 * area.height)
        let region = CGRect(x: point.x - far.width, y: point.y - far.height, width: far.width * 2, height: far.height * 2)
        var waiting = [Part(element: root, clip: pane.frame.intersection(area), clips: [])]
        // Level by level, so that a long list does not use up the time for everything beside it.
        while !waiting.isEmpty {
            var inside: [Part] = []
            for part in waiting {
                deadline.addTimeInterval(giveWay())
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
            guard isEverywhere || frame.intersects(region) else { return [] }
            guard frame.intersects(part.clip) || Self.windows.contains(role) || isEverywhere && !part.clips.isEmpty else { return [] }
        }
        let own = Self.ownName(element, role), label = own ?? element.string(kAXHelpAttribute) ?? ""
        if let frame {
            consider(element, role, label, frame, part, wish, pane, panes)
            considerWords(element, role, label, frame, part, wish, pane, panes)
        }
        if Self.isControl(role), let frame, isSmall(frame) { next.holder = (element, frame, own != nil) }
        if Self.scrolls.contains(role), let frame {
            next.clip = part.clip.intersection(frame)
            next.clips.insert(element, at: 0)
        }
        // The rows of a table have the same cells as its columns.
        guard role != "AXStaticText", role != "AXColumn", !Self.fields.contains(role), !Self.openers.contains(role) else { return [] }
        return element.children.map { Part(element: $0, clip: next.clip, clips: next.clips, holder: next.holder) }
    }

    private mutating func consider(
        _ element: Element, _ role: String, _ label: String, _ frame: CGRect, _ part: Part, _ wish: MarkWish, _ pane: Pane, _ panes: [Pane]
    ) {
        let isWords = Roles.parts.contains(role) || role == "AXHeading"
        guard isWords || Self.isControl(role) else { return }
        let fit = NameFit.of(label, in: wish.name)
        guard fit != .no, fit == .whole || !isEverywhere && (!isWords || part.holder != nil) else { return }
        let inside = Self.words(of: element, role, label), tight = inside.node.id == element.node.id ? nil : try? inside.frame()
        let namer = tight == nil ? element : inside
        var (element, frame, cost) = (namer, tight ?? frame, isWords ? Self.wordsCost : 0)
        // Words in a control without a name are its name.
        if isWords, let holder = part.holder {
            guard !holder.isNamed else { return }
            (element, frame, cost) = (holder.element, holder.frame, 0)
        }
        take(
            Candidate(element: element, namer: namer, label: label, frame: frame, shown: frame, pane: pane, clips: part.clips, cost: cost + (fit == .whole ? 0 : Self.partlyCosts)),
            within: fit == .whole ? Self.reachWhole : Self.reachPartly, of: wish, in: part.clip, panes)
    }

    /// A word in a letter, or what a cell holds that can be written in.
    private mutating func considerWords(
        _ element: Element, _ role: String, _ label: String, _ frame: CGRect, _ part: Part, _ wish: MarkWish, _ pane: Pane, _ panes: [Pane]
    ) {
        // Far away, some word is always the same as the name of something.
        guard !isEverywhere, role == "AXStaticText" || Self.fields.contains(role), NameFit.of(label, in: wish.name) != .whole else { return }
        for words in (try? MarkWords.all(terms, in: element)) ?? [] {
            guard isInTime() else { return }
            guard let place = try? words.frame(in: element) else { continue }
            if let holder = part.holder {
                // A button is meant as a whole, and so is a cell or a row, unless there is a whole text in it.
                guard Self.texts.contains(holder.element.role) else { return }
                let count = (Self.fields.contains(role) ? element.string(kAXValueAttribute) : label)?.split(whereSeparator: \.isWhitespace).count ?? 0
                if count <= Self.fewWords {
                    guard !holder.isNamed, Self.fields.contains(role) else { return }
                    let cell = Candidate(
                        element: holder.element, namer: holder.element, label: "", frame: holder.frame, shown: holder.frame, pane: pane, clips: part.clips, cost: 0,
                        typed: (element, words))
                    take(cell, within: Self.reachWhole, of: wish, in: part.clip, panes)
                    return
                }
            }
            let found = Candidate(element: element, namer: element, label: words.text, frame: place, shown: place, pane: pane, clips: part.clips, cost: Self.wordsCost, words: words)
            take(found, within: Self.reachWhole, of: wish, in: part.clip.intersection(frame), panes)
        }
    }

    /// Keeps a candidate if it is the best so far.
    private mutating func take(_ one: Candidate, within reach: Double, of wish: MarkWish, in clip: CGRect, _ panes: [Pane]) {
        let shown = one.frame.intersection(clip)
        guard isSmall(one.frame) else { return }
        guard !shown.isNull, isSmall(shown) else {
            if isEverywhere, canScroll(one.clips, to: Self.side(of: one.frame, from: clip)) { Self.add(one, to: &away) }
            return
        }
        let distance = distance(from: wish.point, to: DisplaySpace.frame(shown, in: area))
        guard isEverywhere || distance <= reach else { return }
        let cost = one.cost + distance
        if !isEverywhere, let best, best.cost <= cost { return }
        guard isInFront(one.element, at: shown.middle, one.pane, panes) else { return }
        let found = Candidate(
            element: one.element, namer: one.namer, label: one.label, frame: one.frame, shown: shown, pane: one.pane, clips: one.clips, cost: cost, words: one.words,
            typed: one.typed)
        if isEverywhere { Self.add(found, to: &alike) } else { best = found }
    }

    /// A heading and the words in it have the same name and are one thing.
    private static func add(_ one: Candidate, to all: inout [Candidate]) {
        let around = one.frame.insetBy(dx: -2, dy: -2)
        if !all.contains(where: { around.contains($0.frame) || $0.frame.insetBy(dx: -2, dy: -2).contains(one.frame) }) { all.append(one) }
    }

    /// To the nearest edge, and a little for the middle, so that the nearer of two wins also inside of both.
    private func distance(from point: ScreenPoint, to frame: ScreenFrame) -> Double {
        let dx = max(frame.x - point.x, 0, point.x - frame.x - frame.width), dy = max(frame.y - point.y, 0, point.y - frame.y - frame.height)
        return hypot(dx, dy) + hypot(frame.middle.x - point.x, frame.middle.y - point.y) / 100
    }
}
