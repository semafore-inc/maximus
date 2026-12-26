import ApplicationServices
import Foundation
import MaximusKit

@testable import MaximusSystem

/// A screen of 1000 by 1000 points with made-up windows. Nothing here asks macOS or another app.
final class MadeUpScreen: @unchecked Sendable {
    static let area = CGRect(x: 0, y: 0, width: 1000, height: 1000)
    /// This is what Maximus itself runs as.
    static let own = ProcessInfo.processInfo.processIdentifier

    var panes: [Pane] = []
    private var tops: [Int: FakeNode] = [:]
    private var apps: [pid_t: FakeNode] = [:]
    var menuBarApp: pid_t?
    var isAllowed = true
    var isTypingPassword = false
    /// Called at every question for the windows, which comes first and last.
    var onPanes: (() -> Void)?
    private(set) var hits = 0

    static func owner(_ process: pid_t, _ bundle: String) -> Owner {
        Owner(name: bundle, bundle: bundle, isMaximus: process == own, process: process)
    }

    /// Each new one lies behind those before.
    @discardableResult func window(
        _ process: pid_t, _ frame: CGRect, _ parts: [FakeNode], bundle: String = "com.example.app", layer: Int = 0, top role: String = "AXWindow",
        isListed: Bool = true, isFull: Bool = true
    ) -> FakeNode {
        // Words all over the window, behind everything else, unless the test is about what an app does not say.
        let words = Self.part("AXStaticText", frame, [], [kAXValueAttribute: "Words"])
        let top = Self.part(role, frame, (isFull ? [words] : []) + parts)
        own(top, Self.owner(process, bundle))
        let app = apps[process] ?? FakeNode("AXApplication", app: Self.owner(process, bundle))
        apps[process] = app
        if isListed { app.values[kAXWindowsAttribute] = (app.values[kAXWindowsAttribute] as? [Element] ?? []) + [Element(top)] }
        pane(process, frame, bundle: bundle, layer: layer, top: top)
        return top
    }

    func pane(_ process: pid_t, _ frame: CGRect, bundle: String? = "com.example.app", layer: Int = 0, isSystem: Bool = false, top: FakeNode? = nil) {
        let number = panes.count + 1
        panes.append(Pane(number: number, process: process, bundle: bundle, frame: frame, layer: layer, isSystem: isSystem))
        tops[number] = top
    }

    func menuBar(_ process: pid_t, _ names: [String]) {
        let bar = CGRect(x: 0, y: 0, width: 1000, height: 30)
        let items = names.enumerated().map { Self.part("AXMenuBarItem", CGRect(x: 10 + 80 * $0, y: 0, width: 70, height: 30), name: $1) }
        let top = Self.part("AXMenuBar", bar, items)
        own(top, Self.owner(process, "com.example.app"))
        let app = apps[process] ?? FakeNode("AXApplication", app: Self.owner(process, "com.example.app"))
        apps[process] = app
        app.values[kAXMenuBarAttribute] = Element(top)
        pane(1, bar, bundle: nil, layer: Pane.menuBarLayer, isSystem: true, top: top)
        menuBarApp = process
    }

    func dock(_ names: [String], minimised: Set<String> = []) {
        let strip = CGRect(x: 300, y: 940, width: 60 * CGFloat(names.count), height: 60)
        let items = names.enumerated().map { Self.part("AXDockItem", CGRect(x: 300 + 60 * $0, y: 940, width: 60, height: 60), name: $1, [kAXSubroleAttribute: minimised.contains($1) ? "AXMinimizedWindowDockItem" : "AXApplicationDockItem"]) }
        let list = Self.part("AXList", strip, items)
        let app = FakeNode("AXApplication", app: Self.owner(2, Pane.dock))
        own(list, Self.owner(2, Pane.dock))
        app.values[kAXChildrenAttribute] = [Element(list)]
        apps[2] = app
        pane(2, Self.area, bundle: Pane.dock, layer: Pane.dockLayer, top: list)
    }

    func desktop(_ icons: [FakeNode]) {
        let top = Self.part("AXScrollArea", Self.area, icons)
        let app = FakeNode("AXApplication", app: Self.owner(3, Pane.finder))
        own(top, Self.owner(3, Pane.finder))
        app.values[kAXChildrenAttribute] = [Element(top)]
        apps[3] = app
        pane(3, Self.area, bundle: Pane.finder, layer: -100, top: top)
        pane(2, Self.area, bundle: Pane.dock, layer: -200)
        pane(1, Self.area, bundle: nil, layer: -300, isSystem: true)
    }

    static func part(_ role: String, _ frame: CGRect?, _ parts: [FakeNode] = [], name: String? = nil, _ more: [String: Any] = [:]) -> FakeNode {
        var values = more
        if let frame { (values[kAXPositionAttribute], values[kAXSizeAttribute]) = (frame.origin, frame.size) }
        if let name { values[kAXTitleAttribute] = name }
        let node = FakeNode(role, values)
        if !parts.isEmpty { node.values[kAXChildrenAttribute] = parts.map(Element.init) }
        parts.forEach { $0.values[kAXParentAttribute] = Element(node) }
        return node
    }

    func answerAtOnce() { apps.values.flatMap { [$0] }.forEach(answerAtOnce); tops.values.forEach(answerAtOnce) }
    private func answerAtOnce(_ node: FakeNode) {
        node.answersAtOnce = true
        inside(node).forEach(answerAtOnce)
    }

    private func own(_ node: FakeNode, _ owner: Owner) {
        node.owner = owner
        inside(node).forEach { own($0, owner) }
    }

    private func inside(_ node: FakeNode) -> [FakeNode] {
        (node.values[kAXChildrenAttribute] as? [Element] ?? []).compactMap { $0.node as? FakeNode }
    }

    private func deepest(_ node: FakeNode, _ point: CGPoint) -> FakeNode? {
        for next in inside(node).reversed() { if let hit = deepest(next, point) { return hit } }
        return (try? Element(node).frame())?.contains(point) == true ? node : nil
    }

    private func hit(_ point: CGPoint, _ process: pid_t?) -> Element? {
        hits += 1
        for pane in panes where process == nil || tops[pane.number]?.owner?.process == process {
            guard pane.frame.contains(point), let top = tops[pane.number], let hit = deepest(top, point) else { continue }
            return Element(hit)
        }
        return nil
    }

    var screen: ControlScreen {
        ControlScreen(
            isAllowed: { self.isAllowed }, isTypingPassword: { self.isTypingPassword },
            panes: {
                self.onPanes?()
                return self.panes
            },
            app: { Element(self.apps[$0] ?? FakeNode("AXApplication")) }, menuBarApp: { self.menuBarApp }, at: { self.hit($0, $1) })
    }

    func read(hidden: Set<String> = [], seconds: TimeInterval = 5, mostBlank: CGFloat = Blankness.most, mostBare: CGFloat = Blankness.mostBare, isStopped: @escaping () -> Bool = { false }) -> Result<[ListedControl], ControlReadingEnd.Gap> {
        var search = ControlSearch(
            screen: screen, area: Self.area, hidden: hidden, own: Self.own, deadline: Date().addingTimeInterval(seconds), isStopped: isStopped)
        (search.mostBlank, search.mostBare) = (mostBlank, mostBare)
        do { return .success(try search.run()) } catch { return .failure(error as? ControlReadingEnd.Gap ?? .silent) }
    }

    func labels(hidden: Set<String> = []) -> [String]? { try? read(hidden: hidden).get().map(\.label) }
    var gap: ControlReadingEnd.Gap? { if case .failure(let gap) = read() { gap } else { nil } }
}
