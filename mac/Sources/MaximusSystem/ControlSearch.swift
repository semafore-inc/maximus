import ApplicationServices
import Foundation
import MaximusKit

/// One look at everything that a display shows. It ends with every control, or with the reason why some could be missing.
struct ControlSearch {
    typealias Gap = ControlReadingEnd.Gap

    let screen: ControlScreen
    let area: CGRect
    let hidden: Set<String>
    let own: pid_t
    let deadline: Date
    let isStopped: () -> Bool
    /// The share of a window that may be left over. Only the tests change it, to compare.
    var mostBlank = Blankness.most
    var mostBare = Blankness.mostBare

    /// The core sends no more than these.
    static let most = 200
    static let mostParts = 8_000
    /// An area of this size that its app says nothing about could hold a control: 100 by 100 points.
    static let blank: CGFloat = 10_000

    private struct Part {
        let element: Element
        /// Its place in `parents`, or -1 at the top.
        let parent: Int
        /// The window that it is in.
        var pane: Int
        /// What can be seen of the things in it.
        var clip: CGRect
        var isInField = false
        var isInRow = false
        var isInPressed = false
        var isInWindow = false
        var isInPage = false
        /// The names of the columns, which a table has without any row.
        var isHeader = false
        /// The control that has no name yet, and takes the first words inside it.
        var unnamed: Int?
    }

    private struct Found {
        var label: String
        /// Only if there are no words inside it.
        let hint: String
        let role: String
        let rect: CGRect
        let pane: Int
        let node: Int
    }

    private struct Blank { let rect: CGRect, pane: Int, node: Int }

    private struct Holder {
        let place: Blank
        /// Not in something that can be pressed or written into as a whole.
        let isAlone: Bool
        /// The empty space of a list of macOS is a part of it. A page says "list" for anything.
        let tellsAll: Bool
    }

    /// What one part has in it.
    private struct Content {
        /// Whether the part itself shows anywhere.
        let hasPlace: Bool
        /// Something that takes up space, also if it is scrolled out of sight.
        var isThere = false
        /// Something that shows.
        var isShown = false
        /// The same without the names of columns.
        var hasItems = false
    }

    /// Front to back, without those that the picture leaves out.
    private var panes: [Pane] = []
    private var isExplained: [Bool] = []
    private var dock: CGRect?
    /// For each part that was read, the one that it is in.
    private var parents: [Int] = []
    private var contents: [Content] = []
    private var places: [AnyHashable: Int] = [:]
    private var found: [Found] = []
    private var secrets: [(rect: CGRect, pane: Int)] = []
    private var blanks: [Blank] = []
    /// Pages, groups and the like, which hold what is in them and the space around it.
    private var filled: [Blank] = []
    /// Lists and bars. Their empty space is a part of them, but only if they tell of anything in them.
    private var holders: [Holder] = []
    /// What the apps say is there, and the pages, which may not have loaded.
    private var told: [Int: [CGRect]] = [:]
    private var pages: [(rect: CGRect, pane: Int)] = []

    init(screen: ControlScreen, area: CGRect, hidden: Set<String>, own: pid_t, deadline: Date, isStopped: @escaping () -> Bool) {
        (self.screen, self.area, self.hidden) = (screen, area, hidden)
        (self.own, self.deadline, self.isStopped) = (own, deadline, isStopped)
    }

    mutating func run() throws -> [ListedControl] {
        guard screen.isAllowed() else { throw Gap.notAllowed }
        guard let all = screen.panes() else { throw Gap.silent }
        panes = all.filter { $0.process != own && !($0.bundle.map(hidden.contains) ?? false) }
        isExplained = panes.map { $0.isBackground || $0.isSystem }
        try readApps()
        try readMenuBar()
        try readTheRest()
        try lookForBlanks()
        let controls = try visible()
        // A window that moved or came while the others were read.
        guard screen.panes() == all else { throw Gap.moved }
        return controls
    }

    private func check() throws {
        guard !isStopped() else { throw Gap.stopped }
        guard Date() < deadline else { throw Gap.slow }
        guard !screen.isTypingPassword() else { throw Gap.password }
    }

    // MARK: Which windows

    private mutating func readApps() throws {
        var seen: Set<pid_t> = []
        for index in panes.indices where !isExplained[index] && !shown(panes[index].frame, in: index).isEmpty {
            let pane = panes[index]
            guard pane.layer != Pane.statusLayer, seen.insert(pane.process).inserted else { continue }
            let app = screen.app(pane.process)
            if pane.bundle == Pane.dock {
                try readDock(app)
                continue
            }
            for window in try app.read(kAXWindowsAttribute) as? [Element] ?? [] {
                guard let frame = try window.frame(), let place = match(frame, of: pane.process) else { continue }
                isExplained[place] = true
                try read(Part(element: window, parent: -1, pane: place, clip: panes[place].frame))
            }
            guard let desktop = panes.indices.first(where: { panes[$0].isDesktop && panes[$0].process == pane.process }) else { continue }
            isExplained[desktop] = true
            for part in try app.read(kAXChildrenAttribute) as? [Element] ?? []
            where try part.read(kAXRoleAttribute) as? String == "AXScrollArea" {
                try read(Part(element: part, parent: -1, pane: desktop, clip: panes[desktop].frame))
            }
        }
    }

    /// Its window is as large as the display, and only the strip with the icons is really there.
    private mutating func readDock(_ app: Element) throws {
        guard let index = panes.firstIndex(where: \.isDock) else { return }
        isExplained[index] = true
        for list in try app.read(kAXChildrenAttribute) as? [Element] ?? [] where try list.read(kAXRoleAttribute) as? String == "AXList" {
            guard let frame = try list.frame() else { throw Gap.silent }
            dock = frame.intersection(area)
            try read(Part(element: list, parent: -1, pane: index, clip: frame))
        }
    }

    private mutating func readMenuBar() throws {
        guard let index = panes.firstIndex(where: \.isMenuBar), let app = screen.menuBarApp(), app != own else { return }
        let element = screen.app(app)
        guard !isHidden(element) else { throw Gap.hidden }
        guard let bar = try element.read(kAXMenuBarAttribute) as? Element else { throw Gap.undescribed }
        try read(Part(element: bar, parent: -1, pane: index, clip: panes[index].frame))
    }

    /// Open menus, the right side of the menu bar, and whatever else is no window of its app.
    private mutating func readTheRest() throws {
        for index in panes.indices {
            guard let middle = shown(panes[index].frame, in: index).largest?.middle, !panes[index].isBackground, !panes[index].isSystem,
                !panes[index].isDock
            else { continue }
            try check()
            let hit = screen.at(middle, nil)
            let isOurs = hit?.identity?.process == own
            if isExplained[index] {
                // A window that lets one see through it would hide controls without a word. Below Maximus's own drawings
                // this cannot be asked, and an ordinary window is nearly always solid.
                let isThere = hit?.identity?.processes.contains(panes[index].process) ?? false
                guard isThere || panes[index].isDesktop || (isOurs && panes[index].layer == 0) else { throw Gap.undescribed }
                continue
            }
            guard let hit, !isOurs else { throw Gap.undescribed }
            guard !isHidden(hit) else { throw Gap.hidden }
            // What answers can also be a window behind this one that is just as large. Items on the right of the menu bar are
            // often drawn by another process than the one they belong to.
            let isItsOwn = panes[index].layer == Pane.statusLayer || hit.identity?.processes.contains(panes[index].process) ?? false
            guard isItsOwn, let top = try top(of: hit, in: panes[index]) else { throw Gap.undescribed }
            isExplained[index] = true
            try read(Part(element: top, parent: -1, pane: index, clip: panes[index].frame))
        }
    }

    /// The menu or window that fills this pane.
    private func top(of hit: Element, in pane: Pane) throws -> Element? {
        var next: Element? = hit
        for _ in 0..<40 {
            guard let element = next else { return nil }
            let role = try element.read(kAXRoleAttribute) as? String ?? ""
            if pane.layer == Pane.statusLayer {
                if role == "AXMenuBarItem" { return element }
            } else if Self.containers.contains(role), try element.frame()?.isNearly(pane.frame, within: 12) == true {
                return element
            }
            next = try element.read(kAXParentAttribute) as? Element
        }
        return nil
    }

    private func match(_ frame: CGRect, of process: pid_t, menu: Bool = false) -> Int? {
        panes.indices.first {
            !isExplained[$0] && panes[$0].process == process && (panes[$0].layer == Pane.menuLayer) == menu && panes[$0].layer >= 0
                && panes[$0].frame.isNearly(frame, within: menu ? 12 : 2)
        }
    }

    /// The picture leaves out hidden apps, so their windows cover nothing.
    private func shown(_ rect: CGRect, in pane: Int) -> [CGRect] {
        let covers = panes[..<pane].compactMap { $0.isDock ? dock : $0.isBackground || $0.isSystem && !$0.isMenuBar ? nil : $0.frame }
        return rect.intersection(area).remaining(under: covers)
    }

    private func isShown(_ rect: CGRect, in pane: Int) -> Bool { !rect.isNull && shown(rect, in: pane).largest != nil }

    private func isHidden(_ element: Element) -> Bool {
        guard !hidden.isEmpty else { return false }
        return element.node.owner?.bundle.map(hidden.contains) ?? false
    }

    // MARK: What is in them

    private static let names = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXPositionAttribute, kAXSizeAttribute, kAXChildrenAttribute, kAXTitleAttribute,
        kAXDescriptionAttribute, kAXTitleUIElementAttribute, kAXPlaceholderValueAttribute, kAXHelpAttribute, kAXHiddenAttribute,
    ]
    private static let containers: Set<String> = ["AXWindow", "AXSheet", "AXPopover", "AXDrawer", "AXMenu"]
    private static let fields: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox"]
    private static let controls: Set<String> = fields.union(Roles.pressable).union([
        "AXSlider", "AXIncrementor", "AXColorWell", "AXDateField", "AXTimeField", "AXDateTimeArea", "AXScrollBar", "AXSplitter",
        "AXMenuBarItem", "AXDockItem", "AXSwitch", "AXToggle",
    ])
    private static let scrolls: Set<String> = ["AXScrollArea", "AXWebArea"]
    private static let rows: Set<String> = ["AXRow", "AXCell"]
    /// What is inside shows only while it is open, and then in a window of its own.
    private static let openers: Set<String> = ["AXPopUpButton", "AXMenuButton", "AXMenuBarItem", "AXMenuItem", "AXDockItem"]
    /// Without anything in it, nobody knows what one of these shows.
    private static let areas: Set<String> = [
        "AXWindow", "AXSheet", "AXPopover", "AXGroup", "AXUnknown", "AXLayoutArea", "AXCanvas", "AXScrollArea", "AXWebArea",
        "AXSplitGroup", "AXImage", "AXTabGroup",
    ]
    private static let bars: Set<String> = ["AXToolbar", "AXMenuBar"]
    /// These have nothing in them.
    private static let signs: Set<String> = ["AXProgressIndicator", "AXBusyIndicator", "AXLevelIndicator", "AXHeading"]
    private static let lists: Set<String> = ["AXTable", "AXOutline", "AXList", "AXBrowser", "AXGrid"]
    private static let frameButtons: Set<String> = ["AXCloseButton", "AXMinimizeButton", "AXZoomButton", "AXFullScreenButton"]
    static let minimised = "Minimized window"
    private static let presses: Set<String> = [kAXPressAction, kAXPickAction, kAXIncrementAction, "AXOpen"]

    private mutating func read(_ top: Part) throws {
        var waiting = [top]
        while let part = waiting.popLast() {
            try check()
            guard parents.count < Self.mostParts, found.count < Self.most * 5 else { throw Gap.many }
            waiting += try look(at: part).reversed()
        }
    }

    /// Notes one part, and gives the ones inside it that are still to be read.
    private mutating func look(at part: Part) throws -> [Part] {
        let element = part.element.asked(Self.names)
        guard places[element.node.id] == nil else { return [] }
        guard !isHidden(element) else { throw Gap.hidden }
        guard let role = try element.read(kAXRoleAttribute) as? String else { throw Gap.silent }
        let kind = try element.read(kAXSubroleAttribute) as? String ?? ""
        guard try element.read(kAXHiddenAttribute) as? Bool != true, role != "AXColumn" else { return [] }
        let frame = try element.frame()
        var inside = part
        if Self.containers.contains(role), part.parent >= 0 {
            if let frame, let process = element.node.owner?.process, let place = match(frame, of: process, menu: role == "AXMenu") {
                isExplained[place] = true
                (inside.pane, inside.clip) = (place, panes[place].frame)
            } else if role == "AXMenu" {
                return []
            }
        }
        let rect = frame.map { $0.intersection(inside.clip) } ?? .null
        let node = parents.count
        parents.append(part.parent)
        contents.append(Content(hasPlace: !rect.isNull && !rect.isEmpty))
        places[element.node.id] = node
        if frame?.isEmpty == false, role != "AXScrollBar", !Self.frameButtons.contains(kind), !(part.isInWindow && role == "AXStaticText") {
            fill(part.parent, isShown: contents[node].hasPlace, isHeader: part.isHeader)
        }
        // Also one without a place: it could be in the picture.
        if kind == "AXSecureTextField" {
            secrets.append((frame == nil ? inside.clip : rect, inside.pane))
            return []
        }
        // Long lists hold thousands of rows that cannot be seen.
        if Self.rows.contains(role), frame != nil, rect.isNull || rect.isEmpty { return [] }
        try note(element, role, kind, rect, hasFrame: frame != nil, node, &inside)
        if role == "AXWebArea" {
            pages.append((rect, inside.pane))
            inside.isInPage = true
        }
        if Self.scrolls.contains(role), frame != nil { inside.clip = rect.isNull ? .zero : rect }
        return try children(of: element, role, node, inside)
    }

    /// What holds a thing has something in it. If that one has no place itself, so has the one around it.
    private mutating func fill(_ holder: Int, isShown: Bool, isHeader: Bool) {
        var next = holder
        while next >= 0 {
            contents[next].isThere = true
            if isShown { contents[next].isShown = true }
            if isShown, !isHeader { contents[next].hasItems = true }
            guard !contents[next].hasPlace else { return }
            next = parents[next]
        }
    }

    private mutating func note(
        _ element: Element, _ role: String, _ kind: String, _ rect: CGRect, hasFrame: Bool, _ node: Int, _ part: inout Part
    ) throws {
        let isControl = try isControl(element, role, part)
        if !rect.isNull, !rect.isEmpty, try tells(element, role, rect, part, isControl: isControl) { told[part.pane, default: []].append(rect) }
        if role == "AXStaticText" || role == "AXImage", let place = part.unnamed, found[place].label.isEmpty, hasFrame, isShown(rect, in: part.pane) {
            let words = try name(element, role, part)
            if !words.isEmpty {
                found[place].label = words
                part.unnamed = nil
            }
        }
        let isAlone = !part.isInPressed && !part.isInField && hasFrame && !panes[part.pane].isDesktop
        if try isHolder(element, role) {
            holders.append(Holder(place: Blank(rect: rect, pane: part.pane, node: node), isAlone: isAlone, tellsAll: !part.isInPage || !Self.lists.contains(role)))
        }
        if Self.areas.contains(role), !Self.containers.contains(role), role != "AXSplitGroup" { filled.append(Blank(rect: rect, pane: part.pane, node: node)) }
        if isControl {
            guard hasFrame else { throw Gap.silent }
            let isPressed = !Self.rows.contains(role) && !Self.fields.contains(role)
            // The Dock tells the title of the window, and shows only a small picture of it.
            let isMinimised = kind == "AXMinimizedWindowDockItem"
            let label = isMinimised ? Self.minimised : try name(element, role, part)
            part.unnamed = nil
            if !rect.isNull, !rect.isEmpty {
                let hint = part.isInField || Self.fields.contains(role) ? "" : try element.text(kAXHelpAttribute) ?? ""
                found.append(Found(label: label, hint: hint, role: Roles.words(role: role, subrole: kind), rect: rect, pane: part.pane, node: node))
                if label.isEmpty, !part.isInField, !Self.fields.contains(role) { part.unnamed = found.count - 1 }
            }
            part.isInPressed = part.isInPressed || isPressed
            part.isInField = part.isInField || Self.fields.contains(role)
            part.isInRow = part.isInRow || role == "AXRow"
        } else if Self.areas.contains(role), isAlone {
            // A picture with a name is only a picture.
            if try role != "AXImage" || element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute) == nil {
                blanks.append(Blank(rect: rect, pane: part.pane, node: node))
            }
        }
        part.isInWindow = role == "AXWindow"
    }

    /// Whether it accounts for its whole place. An area does not, even if a press anywhere in it does something.
    private func tells(_ element: Element, _ role: String, _ rect: CGRect, _ part: Part, isControl: Bool) throws -> Bool {
        if role == "AXStaticText" { return true }
        if role == "AXImage" { return try element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute) != nil }
        if try Self.areas.contains(role) || isHolder(element, role) { return isControl && rect.area < Self.blank }
        return isControl || Self.signs.contains(role)
    }

    /// A list, a bar or a heading that only says what kind of thing it is. An app may draw all that is in it.
    private func isHolder(_ element: Element, _ role: String) throws -> Bool {
        if role == "AXHeading" { return try element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute) ?? element.text(kAXValueAttribute) == nil }
        return Self.lists.contains(role) || Self.bars.contains(role)
    }

    /// A page can make a button of a group, a picture or plain words, and only its actions tell.
    private func isControl(_ element: Element, _ role: String, _ part: Part) throws -> Bool {
        if role == "AXCell" { return !part.isInRow }
        if Self.controls.contains(role) { return true }
        guard !part.isInPressed, !Self.containers.contains(role) else { return false }
        return try element.node.actions().contains(where: Self.presses.contains)
    }

    private func children(of element: Element, _ role: String, _ node: Int, _ part: Part) throws -> [Part] {
        guard role != "AXStaticText" else { return [] }
        // Asking every closed menu would take long.
        if Self.openers.contains(role), !panes.contains(where: { $0.layer == Pane.menuLayer }) { return [] }
        guard let children = try element.read(kAXChildrenAttribute) else { return [] }
        // An empty list looks like any other empty list to macOS.
        guard let children = children as? [Element] else {
            if let empty = children as? [Any], empty.isEmpty { return [] }
            throw Gap.silent
        }
        let header = Self.lists.contains(role) ? try element.read(kAXHeaderAttribute) as? Element : nil
        return children.map {
            Part(
                element: $0, parent: node, pane: part.pane, clip: part.clip, isInField: part.isInField, isInRow: part.isInRow,
                isInPressed: part.isInPressed, isInWindow: part.isInWindow, isInPage: part.isInPage,
                isHeader: header?.node.id == $0.node.id, unnamed: part.unnamed)
        }
    }

    /// Never what a field holds. If the name could come from there, there is none.
    private func name(_ element: Element, _ role: String, _ part: Part) throws -> String {
        guard !part.isInField else { return "" }
        var label = try element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute)
        if label == nil, let title = try element.read(kAXTitleUIElementAttribute) as? Element,
            try title.read(kAXRoleAttribute) as? String == "AXStaticText", let place = try visiblePlace(of: title, in: part.pane),
            isShown(place, in: part.pane)
        {
            label = try title.text(kAXValueAttribute)
        }
        if role == "AXStaticText" { label = try label ?? element.text(kAXValueAttribute) }
        guard Self.fields.contains(role) else { return label ?? "" }
        label = try label ?? element.text(kAXPlaceholderValueAttribute) ?? element.text(kAXHelpAttribute)
        guard let label else { return "" }
        let held = try element.read(kAXValueAttribute) as? String ?? ""
        return Self.share(label, held) ? "" : label
    }

    /// Without what is scrolled out of sight.
    private func visiblePlace(of title: Element, in pane: Int) throws -> CGRect? {
        guard var place = try title.frame()?.intersection(panes[pane].frame) else { return nil }
        var next = try title.read(kAXParentAttribute) as? Element
        for _ in 0..<40 {
            guard let element = next else { return place }
            if let role = try element.read(kAXRoleAttribute) as? String, Self.scrolls.contains(role), let frame = try element.frame() {
                place = place.intersection(frame)
            }
            next = try element.read(kAXParentAttribute) as? Element
        }
        return nil
    }

    /// One of them holds all the words of the other, in the same order.
    static func share(_ one: String, _ other: String) -> Bool {
        func words(_ text: String) -> [Substring] { text.lowercased().split { !$0.isLetter && !$0.isNumber } }
        let (a, b) = (words(one), words(other))
        let (short, long) = a.count < b.count ? (a, b) : (b, a)
        // Signs alone are no words. Then only the same signs count.
        guard !short.isEmpty else { return !other.isEmpty && one.contains(other) }
        return long.indices.dropLast(short.count - 1).contains { long[$0...].starts(with: short) }
    }

    // MARK: What of it shows

    private func lookForBlanks() throws {
        for secret in secrets where !shown(secret.rect, in: secret.pane).isEmpty { throw Gap.password }
        let bare = blanks.filter { !contents[$0.node].isThere } + holders.filter { $0.isAlone && !contents[$0.place.node].isShown }.map(\.place)
        for blank in bare {
            let size = blank.rect.isNull ? 0 : shown(blank.rect, in: blank.pane).reduce(0) { $0 + $1.area }
            guard size < Self.blank else { throw Gap.undescribed }
        }
        var told = told
        for holder in holders where holder.tellsAll && contents[holder.place.node].hasItems && !holder.place.rect.isNull {
            told[holder.place.pane, default: []].append(holder.place.rect)
        }
        // Also with something in it, if that is only a small part.
        let windows = panes.indices.filter { isExplained[$0] && panes[$0].isWindow }.map { (rect: panes[$0].frame, pane: $0) }
        for place in windows + pages where !place.rect.isNull && !panes[place.pane].isDesktop {
            try check()
            guard !Blankness(of: shown(place.rect, in: place.pane), told: told[place.pane] ?? []).isTooLarge(most: mostBlank) else { throw Gap.undescribed }
        }
        var held = told
        for area in filled where contents[area.node].isShown && !area.rect.isNull { held[area.pane, default: []].append(area.rect) }
        for place in windows {
            try check()
            let bare = Blankness(of: shown(place.rect, in: place.pane), told: held[place.pane] ?? [])
            guard !bare.isTooLarge(most: mostBare) else { throw Gap.undescribed }
        }
    }

    private func visible() throws -> [ListedControl] {
        var controls: [ListedControl] = []
        for one in found {
            guard let piece = shown(one.rect, in: one.pane).largest, let point = try inFront(one, piece) else { continue }
            guard controls.count < Self.most else { throw Gap.many }
            controls.append(
                ListedControl(label: one.label.isEmpty ? one.hint : one.label, role: one.role, point: DisplaySpace.point(point, in: area)))
        }
        return controls
    }

    /// Something in the same window can lie over it, or it can be scrolled out of sight. The app knows.
    ///
    /// - Returns: a point where it shows, or nothing if it does nowhere.
    private func inFront(_ one: Found, _ piece: CGRect) throws -> CGPoint? {
        let (dx, dy) = (piece.width / 4, piece.height / 4)
        let around = [(-dx, -dy), (dx, -dy), (-dx, dy), (dx, dy)].map { CGPoint(x: piece.midX + $0.0, y: piece.midY + $0.1) }
        for point in [piece.middle] + around {
            try check()
            let pane = panes[one.pane]
            let process = pane.isMenuBar ? screen.menuBarApp() : pane.layer == Pane.statusLayer ? nil : pane.process
            guard let hit = screen.at(point, process) else { throw Gap.silent }
            // Maximus itself lies over it, and the picture leaves that out.
            if process == nil, hit.identity?.process == own { return point }
            guard let node = try place(of: hit) else { throw Gap.undescribed }
            if isInside(node, one.node) || isInside(one.node, node) { return point }
        }
        return nil
    }

    private func place(of hit: Element) throws -> Int? {
        var next: Element? = hit
        for _ in 0..<40 {
            guard let element = next else { return nil }
            if let place = places[element.node.id] { return place }
            try check()
            next = try element.read(kAXParentAttribute) as? Element
        }
        return nil
    }

    private func isInside(_ node: Int, _ other: Int) -> Bool {
        var next = node
        while next > other { next = parents[next] }
        return next == other
    }
}

extension Element {
    /// On the whole desktop, from the top left. Nothing if it has no place, or none that is a number.
    func frame() throws -> CGRect? {
        guard let origin = try read(kAXPositionAttribute) as? CGPoint, let size = try read(kAXSizeAttribute) as? CGSize else { return nil }
        let frame = CGRect(origin: origin, size: size)
        return frame.isNumber ? frame : nil
    }
}
