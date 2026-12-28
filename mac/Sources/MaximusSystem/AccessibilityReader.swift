import AppKit
import ApplicationServices
import Carbon.HIToolbox
import Foundation
import MaximusKit
import os

private let log = Logger(subsystem: "inc.semafore.maximus", category: "reading")

/// Finds controls. The real one asks macOS; tests answer with a small tree.
struct ControlFinder: Sendable {
    let isAllowed: @Sendable () -> Bool
    let at: @Sendable (CGPoint) -> Element?
    /// What has the keyboard. Nothing if nothing has it, and an error if that could not be found out.
    let focused: @Sendable () throws -> Element?
    /// The app that keys would go to.
    let focusedApp: @Sendable () -> Owner?
    /// The window an app has in front, for a menu or when nothing has the keyboard. Nothing if it has none.
    let frontWindow: @Sendable (pid_t) throws -> Element?

    /// While one of Maximus's own panels has the keyboard, `focused` looks in the app in front, which gets it back.
    static func real(isOwnKeyboard: @escaping @Sendable () -> Bool, isLeaving: @escaping @Sendable () -> Bool) -> ControlFinder {
        ControlFinder(
            isAllowed: { AXIsProcessTrusted() }, at: { Element.at($0) },
            focused: {
                waitForOthers(isOwnKeyboard, isLeaving)
                guard isOwnKeyboard() else { return try Element.everything.read(kAXFocusedUIElementAttribute) as? Element }
                guard let front = NSWorkspace.shared.frontmostApplication else { throw NoAnswer() }
                return try Element.app(front.processIdentifier).read(kAXFocusedUIElementAttribute) as? Element
            },
            focusedApp: {
                waitForOthers(isOwnKeyboard, isLeaving)
                let app = isOwnKeyboard() ? nil : Element.everything.element(kAXFocusedApplicationAttribute)?.node.owner
                return app ?? NSWorkspace.shared.frontmostApplication.map(Owner.init)
            },
            frontWindow: { process in
                let app = Element.app(process)
                return try (app.read(kAXFocusedWindowAttribute) ?? app.read(kAXMainWindowAttribute)) as? Element
            })
    }

    /// After the bar gave up the keyboard, macOS needs a moment to give it to the app in front. If that takes longer than
    /// this, the bar is what is read, and then nothing is typed.
    /// To bring another app to the front takes longer than to let go of a panel.
    private static func waitForOthers(_ isOwnKeyboard: () -> Bool, _ isLeaving: () -> Bool) {
        let own = ProcessInfo.processInfo.processIdentifier
        for _ in 0..<(isLeaving() ? 40 : 10) {
            guard !isOwnKeyboard(), isLeaving() || NSWorkspace.shared.frontmostApplication?.processIdentifier != own,
                Element.everything.element(kAXFocusedApplicationAttribute)?.node.owner?.isMaximus == true
            else { return }
            usleep(10_000)
        }
    }
}

/// Reads the real control under a point, or the focused one, through Accessibility. Reads only: it never presses.
public final class AccessibilityReader: TargetReading, @unchecked Sendable {
    private let queue = DispatchQueue(label: "maximus.accessibility", qos: .userInteractive)
    private let displays: @MainActor (Int) -> CGRect?
    private let hidden: HiddenApps
    private let finder: ControlFinder

    @MainActor init(hidden: HiddenApps, finder: ControlFinder, displays: @escaping @MainActor (Int) -> CGRect?) {
        self.hidden = hidden
        self.finder = finder
        self.displays = displays
    }

    @MainActor public func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
        if let app = check.app {
            return queue.async { [hidden] in
                let reading = InstalledApps.reading(app)
                let isHidden = reading.at.bundle.map(hidden.now.contains) ?? false
                Task { @MainActor in reply(isHidden ? .hidden : reading) }
            }
        }
        guard let display = displays(check.display) else { return reply(.nothing) }
        let start = check.point.map { DisplaySpace.point($0, on: display) }
        let end = check.end.map { DisplaySpace.point($0, on: display) }
        let version = hidden.version
        queue.async { [self] in
            // Where a drag ends is not known to be harmless, so it always counts as needing a yes.
            var reading = readNow(start, end: end, window: check.needsWindow || end != nil ? .always : .ifLikely)
            // Apps can report no focus briefly after a click or a shortcut. Retry reads only.
            if start == nil, check.target != nil {
                for _ in 0..<5 {
                    guard !reading.at.found, !reading.at.own, reading.at != .hidden else { break }
                    usleep(30_000)
                    reading = readNow(start, end: end, window: check.needsWindow ? .always : .ifLikely)
                }
            }
            Task { @MainActor in
                // The person hid an app in the meantime. What was read may be from it.
                guard version == hidden.version else { return read(check, reply: reply) }
                reply(reading)
            }
        }
    }

    /// Asks the other app and waits for its answer, so never call it on the main thread.
    nonisolated func readNow(_ start: CGPoint?, end: CGPoint?, window: WindowUse = .ifLikely) -> ControlReading {
        guard finder.isAllowed() else { return .nothing }
        guard let start else { return readFocus(window) }
        let element = finder.at(start)
        guard !isHidden(element), !hidden.areInTheWay(at: start, of: element?.identity?.processes ?? []) else { return .hidden }
        guard let element else { return .nothing }
        var (to, endIdentity): (Place?, ControlIdentity?)
        if let end {
            let last = finder.at(end)?.control
            endIdentity = last?.identity
            let isOutOfReach = isHidden(last) || hidden.areInTheWay(at: end, of: endIdentity?.processes ?? [])
            to = isOutOfReach ? .hidden : last?.place ?? Place(found: false, secure: nil)
        }
        return Self.reading(
            of: element, isFocus: false, to: to, endIdentity: endIdentity, use: window, isHidden: hidden.contains,
            frontWindow: finder.frontWindow)
    }

    nonisolated private func readFocus(_ use: WindowUse) -> ControlReading {
        let app = finder.focusedApp()
        guard !hidden.contains(app) else { return .hidden }
        guard let element = try? finder.focused() as Element?? else { return .nothing }
        guard let element else {
            // The app answered, and nothing in it has the keyboard. Keys still go to that app.
            guard let app else { return .nothing }
            let window = Result { app.isMaximus ? nil : try finder.frontWindow(app.process) }
            guard !isHidden(try? window.get()) else { return .hidden }
            let (title, context) = Self.about(window, value: nil, isRead: use != .never, isHidden: hidden.contains)
            var reading = ControlReading(
                at: Place(found: false, app: app.name, bundle: app.bundle, own: app.isMaximus), window: title,
                identity: ControlIdentity(process: app.process, element: nil), context: context ?? [])
            reading.isIncomplete = context == nil
            return reading
        }
        guard !isHidden(element) else { return .hidden }
        return Self.reading(of: element, isFocus: true, use: use, isHidden: hidden.contains, frontWindow: finder.frontWindow)
    }

    /// Reads the window in front as for an approval, and tells only how that went. Nothing in it is pressed or kept.
    @MainActor public func checkWindow(reply: @escaping @MainActor (WindowCheck) -> Void) {
        let version = hidden.version
        queue.async { [self] in
            let check = checkWindowNow()
            Task { @MainActor in reply(version == hidden.version ? check : .hidden) }
        }
    }

    nonisolated func checkWindowNow() -> WindowCheck {
        guard finder.isAllowed(), let app = finder.focusedApp(), !app.isMaximus else { return .nothing }
        guard !hidden.contains(app) else { return .hidden }
        guard let window = try? finder.frontWindow(app.process) else { return .nothing }
        guard !isHidden(window) else { return .hidden }
        let control = (try? finder.focused())?.control
        let start = ContinuousClock.now
        let look = WindowReader.look(window, control: control, isHidden: hidden.contains)
        return .read(app: app.name, WindowLook(parts: look.parts, seconds: (ContinuousClock.now - start) / .seconds(1), end: look.end))
    }

    /// The field that has the keyboard, for a check that it keeps it. An error if it is in a hidden app.
    nonisolated func focusIdentity() throws -> ControlIdentity? {
        let app = finder.focusedApp()
        guard !hidden.contains(app) else { throw NoAnswer() }
        guard let element = try finder.focused()?.control else { return app.map { ControlIdentity(process: $0.process, element: nil) } }
        guard !isHidden(element), let identity = element.identity else { throw NoAnswer() }
        return identity
    }

    /// A web page can run in a process of its own, so its window counts too.
    nonisolated private func isHidden(_ element: Element?) -> Bool {
        guard let element else { return false }
        return hidden.contains(element.node.owner) || hidden.contains(element.window?.node.owner)
    }

    /// Whether to read what is in the window, which can take a moment.
    enum WindowUse {
        case never
        /// Only for the kinds of control that often need a yes. If another one does, it is read then.
        case ifLikely
        case always
    }

    /// `isFocus` is true for the control that has the keyboard, and false for one under a point.
    nonisolated static func reading(
        of element: Element, isFocus: Bool, to: Place? = nil, endIdentity: ControlIdentity? = nil, use: WindowUse = .ifLikely,
        isHidden: @escaping (Owner?) -> Bool = { _ in false }, frontWindow: (pid_t) throws -> Element? = { _ in nil }
    ) -> ControlReading {
        let control = element.control
        let place = control.place
        var window = Result { try control.window(orInFront: frontWindow) }
        let value = Result { try control.readOpenText() }
        if case .failure(let error) = value { window = .failure(error) }
        // Return in a message can send it, so for the focused control the message counts too.
        let isRead = use == .always || (use == .ifLikely && (isFocus || control.isPressable))
        let held = (try? value.get()) ?? nil
        // Before the window, so that a slow one does not use up its time.
        let isField = isRead && isFocus && place.secure == false && ItemWords.fields.contains(control.role)
        var around = isField ? Self.around(control, isHidden) : nil
        let (title, context) = about(window, control: control, value: held, isRead: isRead, isHidden: isHidden)
        var reading = ControlReading(
            at: place, to: to, window: title, value: held.map { CardText.start($0, CardText.longestValue) },
            browserUI: BrowserParts.isBrowser(place.bundle) ? control.rolesUpward.flatMap(BrowserParts.isOwnPart) : nil,
            identity: control.identity, endIdentity: endIdentity, context: context ?? [])
        if place.secure == false, !place.own {
            reading.state = control.observedState
            reading.scroll = element.observedScroll
        }
        reading.isIncomplete = context == nil
        // For a button, the window is enough if it could be read and names no file that may be from long ago.
        if isRead, !isFocus, control.isPressable, context?.contains(where: { $0.name == WindowReader.fileName }) ?? true {
            around = Self.around(control, isHidden)
        }
        reading.around = around
        if isFocus, ItemWords.fields.contains(control.role) {
            reading.field = (try? element.frame()) ?? nil
            reading.isEmptyField = held == nil && place.secure == false && control.isEmptyField
        }
        reading.skippedWindow = use == .ifLikely && !isRead
        return reading
    }

    /// The core waits 5 seconds for the whole look, and the window may take 2 of them.
    nonisolated private static let longestLookAround: TimeInterval = 0.5

    /// Nothing if it could not be read to its end.
    nonisolated private static func around(_ control: Element, _ isHidden: @escaping (Owner?) -> Bool) -> [Detail]? {
        guard !control.node.isSecureInputOn else { return nil }
        let start = Date()
        let found = Result { try ItemWords.around(control, until: start.addingTimeInterval(longestLookAround), isHidden: isHidden) }
        let ms = Int(Date().timeIntervalSince(start) * 1000)
        // Without this, nobody can find out why a message still asks. It holds nothing of what is on the screen.
        switch found {
        case .success(let around):
            let groups = around.climbed.joined(separator: ", ")
            log.notice("around a control: \(around.details == nil ? "not found" : "found", privacy: .public), \(groups, privacy: .public), \(ms) ms")
            return around.details
        case .failure(let error):
            let why = (error as? NoAnswer)?.why ?? "\(type(of: error))"
            log.notice("around a control: not read, \(why, privacy: .public), \(ms) ms")
            return nil
        }
    }

    /// The title of a window and what is in it. Nothing for `context` if any of it did not answer.
    nonisolated private static func about(
        _ window: Result<Element?, any Error>, control: Element? = nil, value: String?, isRead: Bool, isHidden: @escaping (Owner?) -> Bool
    ) -> (title: String?, context: [Detail]?) {
        do {
            guard let window = try window.get() else { return (nil, isRead ? CardText.fitted([], value: value) : []) }
            let title = try window.text(kAXTitleAttribute)
            return (title, isRead ? WindowReader.context(window, control: control, value: value, isHidden: isHidden) : [])
        } catch {
            return (nil, isRead ? nil : [])
        }
    }
}

/// The names the core knows roles by.
enum Roles {
    private static let bySubrole: [String: String] = [
        "AXSecureTextField": "secure text field", "AXSearchField": "search field", "AXCloseButton": "close button",
        "AXMinimizeButton": "minimize button", "AXZoomButton": "zoom button", "AXFullScreenButton": "full screen button",
        "AXSwitch": "switch", "AXToggle": "toggle", "AXTabButton": "tab", "AXOutlineRow": "outline row",
        "AXDockItem": "dock item", "AXApplicationDockItem": "dock item",
    ]
    private static let byRole: [String: String] = [
        "AXCheckBox": "check box", "AXPopUpButton": "pop up button", "AXTextField": "text field",
    ]

    /// `AXMenuBarItem` becomes `menu bar item`.
    static func words(role: String, subrole: String) -> String {
        if let known = bySubrole[subrole] ?? byRole[role] { return known }
        return role.replacingOccurrences(of: "AX", with: "", options: .anchored)
            .replacingOccurrences(of: "([a-z])([A-Z])", with: "$1 $2", options: .regularExpression).lowercased()
    }

    /// A click there selects something or puts the cursor there, and does no more.
    private static let calm: Set<String> = [
        "row", "outline row", "cell", "list item", "tree item", "text field", "search field", "text area", "combo box", "slider",
        "scroll bar", "splitter", "value indicator", "title bar", "window", "scroll area", "list", "table", "outline", "canvas",
        "layout area", "layout item", "browser", "grid", "split group",
    ]
    /// A mouse that comes up on it could do something. A page can make a button of a group, a picture or plain words.
    static func isClickable(_ words: String) -> Bool { !calm.contains(words) }

    /// Holds what is typed. Whatever else has the keyboard may do something with every letter, and a cell may open an editor
    /// with the first one, which is another control.
    static func takesLetters(_ words: String) -> Bool { ["text field", "text area", "search field", "combo box"].contains(words) }

    /// Parts of a control that a point can land on. The control is what they sit in.
    static let parts: Set<String> = ["AXStaticText", "AXImage"]
    static let pressable: Set<String> = [
        "AXButton", "AXMenuItem", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXCell",
        "AXRow", "AXDisclosureTriangle",
    ]
}

/// One control as its app describes it. `RealNode` asks the app; tests build a small tree.
protocol AccessibleNode {
    /// A string, an `Element` or a list of them. Nothing means that the control has no such thing. An app that did not
    /// answer is an error instead.
    func read(_ name: String) throws -> Any?
    /// Nothing when the control is gone.
    var owner: Owner? { get }
    /// macOS turns this on while someone types a password in any app.
    var isSecureInputOn: Bool { get }
    /// Equal for the same control only.
    var id: AnyHashable { get }
    /// What its app lets others do with it, such as `AXPress`.
    func actions() throws -> [String]
}

/// A control that can answer many things at once.
protocol AskableNode: AccessibleNode {
    func asked(_ names: [String]) -> any AccessibleNode
}

struct Owner {
    let name: String, bundle: String?, isMaximus: Bool
    var process: pid_t = 0
}

extension Owner {
    init(_ app: NSRunningApplication) {
        self.init(
            name: app.localizedName ?? "", bundle: app.bundleIdentifier,
            isMaximus: app.processIdentifier == ProcessInfo.processInfo.processIdentifier, process: app.processIdentifier)
    }
}

struct NoAnswer: Error {
    /// Which question and which error of macOS, such as `AXHelp -25200`. Never anything that is on the screen.
    var why = ""
}
/// There was not enough time to read everything.
struct TooLong: Error {}
struct TooMuch: Error {}

struct RealNode: AccessibleNode {
    let ax: AXUIElement

    func read(_ name: String) throws -> Any? {
        var value: CFTypeRef?
        let answer = AXUIElementCopyAttributeValue(ax, name as CFString, &value)
        if answer == .success { return Self.readable(value) }
        guard Self.saysNone(answer, for: name) else { throw NoAnswer(why: "\(name) \(answer.rawValue)") }
        return nil
    }

    /// Whether the app answered that there is no such thing. For the text area of a plain document, such as in TextEdit,
    /// macOS answers `failure` when there is no description. Only there: what tells a password field has to be certain.
    static func saysNone(_ answer: AXError, for name: String) -> Bool {
        switch answer {
        case .noValue, .attributeUnsupported: true
        case .failure: name == kAXDescriptionAttribute
        default: false
        }
    }

    static func readable(_ value: CFTypeRef?) -> Any? {
        guard let value else { return nil }
        if CFGetTypeID(value) == AXUIElementGetTypeID() { return Element(value as! AXUIElement) }
        if CFGetTypeID(value) == AXValueGetTypeID() {
            var (point, size) = (CGPoint.zero, CGSize.zero)
            if AXValueGetValue(value as! AXValue, .cgPoint, &point) { return point }
            if AXValueGetValue(value as! AXValue, .cgSize, &size) { return size }
        }
        // Swift lets any list pass for a list of controls, so each entry is looked at.
        if let list = value as? [AnyObject], list.allSatisfy({ CFGetTypeID($0) == AXUIElementGetTypeID() }) {
            return list.map { Element($0 as! AXUIElement) }
        }
        return value
    }

    var owner: Owner? { process.map(Self.owner(of:)) }

    /// Nothing when the control is gone.
    var process: pid_t? {
        var pid: pid_t = 0
        return AXUIElementGetPid(ax, &pid) == .success ? pid : nil
    }

    static func owner(of process: pid_t) -> Owner {
        NSRunningApplication(processIdentifier: process).map(Owner.init)
            ?? Owner(name: "", bundle: nil, isMaximus: process == ProcessInfo.processInfo.processIdentifier, process: process)
    }

    var id: AnyHashable { AnyHashable(ax) }

    var isSecureInputOn: Bool { IsSecureEventInputEnabled() }

    func actions() throws -> [String] {
        var names: CFArray?
        switch AXUIElementCopyActionNames(ax, &names) {
        case .success: return names as? [String] ?? []
        case .noValue, .attributeUnsupported, .actionUnsupported: return []
        default: throw NoAnswer()
        }
    }
}

extension RealNode: AskableNode {
    /// Many things in one question, because every question to another app takes time.
    func asked(_ names: [String]) -> any AccessibleNode {
        var values: CFArray?
        guard AXUIElementCopyMultipleAttributeValues(ax, names as CFArray, [], &values) == .success, let values = values as? [AnyObject]
        else { return self }
        return KnownNode(node: self, known: KnownNode.answers(names, values))
    }
}

/// A control with some answers that are already there. Everything else is asked when it is needed.
struct KnownNode: AccessibleNode {
    let node: any AccessibleNode
    let known: [String: Result<Any?, NoAnswer>]

    /// Never what the control holds, because this is asked before it is known whether it is a password field.
    static let names = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXChildrenAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXTitleUIElementAttribute,
        kAXPlaceholderValueAttribute, kAXHelpAttribute, kAXSelectedAttribute,
    ]

    /// In place of an answer there can be an error, which means the same as for a single question.
    static func answers(_ names: [String], _ values: [AnyObject]) -> [String: Result<Any?, NoAnswer>] {
        guard names.count == values.count else { return [:] }
        var known: [String: Result<Any?, NoAnswer>] = [:]
        for (name, value) in zip(names, values) where !(value is NSNull) {
            var error = AXError.success
            if CFGetTypeID(value) == AXValueGetTypeID(), AXValueGetType(value as! AXValue) == .axError {
                AXValueGetValue(value as! AXValue, .axError, &error)
                let none = RealNode.saysNone(error, for: name)
                known[name] = none ? .success(nil) : .failure(NoAnswer(why: "\(name) \(error.rawValue)"))
            } else {
                known[name] = .success(RealNode.readable(value))
            }
        }
        return known
    }

    func read(_ name: String) throws -> Any? { try known[name].map { try $0.get() } ?? node.read(name) }
    var owner: Owner? { node.owner }
    var isSecureInputOn: Bool { node.isSecureInputOn }
    var id: AnyHashable { node.id }
    func actions() throws -> [String] { try node.actions() }
}

struct Element {
    let node: any AccessibleNode

    /// The same control, with what is needed of every part of a window.
    var asked: Element { asked(KnownNode.names) }

    /// The same control, with these answers from one question.
    func asked(_ names: [String]) -> Element { (node as? any AskableNode).map { Element($0.asked(names)) } ?? self }

    init(_ node: any AccessibleNode) { self.node = node }
    init(_ ax: AXUIElement) { node = RealNode(ax: ax) }

    static func at(_ point: CGPoint) -> Element? { at(point, in: nil) }

    /// - Parameter process: looks only at what this app has there, whatever lies over it.
    static func at(_ point: CGPoint, in process: pid_t?) -> Element? {
        var found: AXUIElement?
        let top = patient(process.map(AXUIElementCreateApplication) ?? AXUIElementCreateSystemWide())
        guard AXUIElementCopyElementAtPosition(top, Float(point.x), Float(point.y), &found) == .success else { return nil }
        return found.map(Element.init)
    }

    static var everything: Element { Element(patient(AXUIElementCreateSystemWide())) }
    static func app(_ process: pid_t) -> Element { Element(patient(AXUIElementCreateApplication(process))) }

    /// Waits no longer than this for an app that does not answer.
    private static func patient(_ ax: AXUIElement) -> AXUIElement {
        AXUIElementSetMessagingTimeout(ax, 0.4)
        return ax
    }

    func read(_ name: String) throws -> Any? { try node.read(name) }
    func value(_ name: String) -> Any? { try? node.read(name) }
    /// Nothing if it is only white space.
    func text(_ name: String) throws -> String? {
        (try read(name) as? String).flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
    }
    func string(_ name: String) -> String? { try? text(name) }
    func element(_ name: String) -> Element? { value(name) as? Element }
    var children: [Element] { value(kAXChildrenAttribute) as? [Element] ?? [] }
    var role: String { string(kAXRoleAttribute) ?? "" }
    var subrole: String { string(kAXSubroleAttribute) ?? "" }
    var window: Element? { element(kAXWindowAttribute) }
    var identity: ControlIdentity? {
        node.owner.map { ControlIdentity(process: $0.process, windowProcess: window?.node.owner?.process, element: node.id) }
    }
    /// Its own window, or for a part of a menu the one its app has in front. Nothing if there is none, as for an icon on
    /// the desktop: another window of the same app would only mislead.
    func window(orInFront front: (pid_t) throws -> Element?) throws -> Element? {
        if let own = try read(kAXWindowAttribute) as? Element { return own }
        if try read(kAXRoleAttribute) as? String == "AXWindow" { return self }
        return try isInMenu() ? node.owner.flatMap { try front($0.process) } : nil
    }
    func isInMenu() throws -> Bool { Self.menus.contains(try read(kAXRoleAttribute) as? String ?? "") }
    private static let menus: Set<String> = ["AXMenuItem", "AXMenuBarItem", "AXMenu"]

    /// The row of a table or a list that it is in.
    func row() throws -> Element? {
        var next: Element? = self
        for _ in 0..<30 {
            guard let element = next, let role = try element.read(kAXRoleAttribute) as? String, role != "AXWindow" else { return nil }
            let above = try element.read(kAXParentAttribute) as? Element
            if role == "AXRow" { return element }
            if !Self.menus.contains(role), let holder = try above?.read(kAXRoleAttribute) as? String, ItemWords.lists.contains(holder) {
                return element
            }
            next = above
        }
        return nil
    }

    /// A sheet hangs on the window that it is about.
    func wholeWindow() throws -> Element {
        var top = self
        for _ in 0..<4 {
            guard let role = try top.read(kAXRoleAttribute) as? String, ["AXSheet", "AXPopover"].contains(role),
                let above = try top.read(kAXParentAttribute) as? Element
            else { break }
            top = try above.read(kAXRoleAttribute) as? String == "AXWindow" ? above : above.read(kAXWindowAttribute) as? Element ?? top
        }
        return top
    }
    var isPressable: Bool { Roles.pressable.contains(role) }

    /// Climbs from a word or a picture inside a button to the button.
    var control: Element {
        guard Roles.parts.contains(role) else { return self }
        var next = element(kAXParentAttribute)
        for _ in 0..<4 {
            guard let parent = next else { break }
            if parent.isPressable { return parent }
            next = parent.element(kAXParentAttribute)
        }
        return self
    }

    /// Its own role and those of everything above it, up to the window. Nothing if one of them did not answer.
    var rolesUpward: [String]? {
        var roles: [String] = []
        var next: Element? = self
        while let element = next, roles.count < 100 {
            guard let role = try? element.read(kAXRoleAttribute) as? String else { return nil }
            roles.append(role)
            if role == "AXWindow" { return roles }
            guard let parent = try? element.read(kAXParentAttribute) as? Element else { return nil }
            next = parent
        }
        return nil
    }

    var label: String { (try? readLabel()) ?? "" }

    /// From the first place that has one. An error if a better place did not answer: "Opens a list" is no name for a
    /// button that may be called "Delete".
    func readLabel() throws -> String {
        if let title = try text(kAXTitleAttribute) ?? text(kAXDescriptionAttribute) { return title }
        if let title = try (read(kAXTitleUIElementAttribute) as? Element)?.text(kAXValueAttribute) { return title }
        if role == "AXStaticText", let text = try text(kAXValueAttribute) { return text }
        if isPressable, let inside = try wordsInside() { return inside }
        return try text(kAXPlaceholderValueAttribute) ?? text(kAXHelpAttribute) ?? ""
    }

    private func wordsInside() throws -> String? {
        try (read(kAXChildrenAttribute) as? [Element])?.first { $0.early.role == "AXStaticText" }?.text(kAXValueAttribute)
    }

    /// The core turns down a control with a much longer name.
    private static let longestName = 2_000
    private static let nameAttributes = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXChildrenAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXTitleUIElementAttribute,
        kAXPlaceholderValueAttribute, kAXHelpAttribute,
    ]

    /// Every name besides `label`, each one once. What a person sees on a control is often one of these. Never what a field
    /// holds. One that does not answer is left out, because some apps never answer for all of them.
    var otherNames: [String] {
        let all: [() throws -> String?] = [
            { try text(kAXTitleAttribute) }, { try text(kAXDescriptionAttribute) },
            { try (read(kAXTitleUIElementAttribute) as? Element)?.text(kAXValueAttribute) },
            { role == "AXStaticText" ? try text(kAXValueAttribute) : nil }, { isPressable ? try wordsInside() : nil },
            { try text(kAXPlaceholderValueAttribute) }, { try text(kAXHelpAttribute) },
        ]
        let found = all.compactMap { (try? $0()) ?? nil }
        return found.reduce(into: [label]) { if !$0.contains($1) { $0.append($1) } }.dropFirst().map { CardText.start($0, Self.longestName) }
    }

    var openText: String? { try? readOpenText() }

    /// What a text field holds, unless it hides it.
    func readOpenText() throws -> String? {
        guard role.contains("Text") || role == "AXComboBox", role != "AXStaticText", node.owner != nil, isSecret == false else { return nil }
        return try text(kAXValueAttribute)
    }

    /// It answered, and holds nothing or only white space. Asked only of a field that hides nothing.
    var isEmptyField: Bool {
        guard isSecret == false, let text = value(kAXValueAttribute) as? String else { return false }
        return text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Whether it hides what is typed. Nothing when the app did not answer, which the core treats as a yes: a name that could
    /// not be read could have been "Password".
    private var isSecret: Bool? {
        guard (try? readLabel()) != nil, !role.isEmpty, let kind = try? read(kAXSubroleAttribute) as? String? else { return nil }
        return kind == "AXSecureTextField" || ((role.contains("Text") || role == "AXComboBox") && node.isSecureInputOn)
    }

    /// Which question the app did not answer, so that nobody knows whether this hides what is typed. Nothing if it did.
    var whyUnsure: String? {
        do {
            guard try !((read(kAXRoleAttribute) as? String) ?? "").isEmpty else { return "no role" }
            _ = try (readLabel(), read(kAXSubroleAttribute))
            return nil
        } catch { return (error as? NoAnswer)?.why ?? "\(type(of: error))" }
    }

    var place: Place {
        guard let owner = node.owner else { return Place(found: false, secure: nil) }
        let known = asked(Self.nameAttributes), secret = known.isSecret
        if secret == nil {
            // Such a control is refused as if it were a password field. This says why, and nothing of what it shows.
            let (why, role, app) = (known.whyUnsure ?? "answered later", known.role, owner.bundle ?? "")
            log.notice("not known whether it hides text: \(why, privacy: .public), \(role, privacy: .public) of \(app, privacy: .public)")
        }
        return Place(
            found: true, label: known.label, names: known.otherNames, role: Roles.words(role: known.role, subrole: known.subrole),
            secure: secret, app: owner.name, bundle: owner.bundle, own: owner.isMaximus)
    }
}


extension Element {
    var observedState: String? {
        guard ["AXCheckBox", "AXRadioButton", "AXSwitch"].contains(role),
            let number = value(kAXValueAttribute) as? NSNumber else { return nil }
        return [0.0: "off", 1.0: "on", 2.0: "mixed"][number.doubleValue]
    }

    var observedScroll: ScrollReading? {
        var current: Element? = self
        for _ in 0..<16 {
            guard let element = current else { return nil }
            if element.role == "AXScrollArea", let identity = element.identity {
                func position(_ name: String) -> Double? {
                    guard let bar = element.value(name) as? Element,
                        let number = bar.value(kAXValueAttribute) as? NSNumber else { return nil }
                    let value = number.doubleValue
                    return value.isFinite && (0...1).contains(value) ? value : nil
                }
                let vertical = position(kAXVerticalScrollBarAttribute)
                let horizontal = position(kAXHorizontalScrollBarAttribute)
                guard vertical != nil || horizontal != nil else { return nil }
                return ScrollReading(identity: identity, vertical: vertical, horizontal: horizontal)
            }
            if element.role == "AXWindow" || element.role == "AXApplication" { return nil }
            current = element.value(kAXParentAttribute) as? Element
        }
        return nil
    }
}
