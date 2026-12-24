import AppKit
import ApplicationServices
import Carbon.HIToolbox
import Foundation
import MaximusKit

/// Finds controls. The real one asks macOS; tests answer with a small tree.
struct ControlFinder: Sendable {
    let isAllowed: @Sendable () -> Bool
    let at: @Sendable (CGPoint) -> Element?
    /// What has the keyboard. Nothing if nothing has it, and an error if that could not be found out.
    let focused: @Sendable () throws -> Element?
    /// The app that keys would go to.
    let focusedApp: @Sendable () -> Owner?

    /// While one of Maximus's own panels has the keyboard, `focused` looks in the app in front, which gets it back.
    static func real(isOwnKeyboard: @escaping @Sendable () -> Bool) -> ControlFinder {
        ControlFinder(
            isAllowed: { AXIsProcessTrusted() }, at: { Element.at($0) },
            focused: {
                waitForOthers(isOwnKeyboard)
                guard isOwnKeyboard() else { return try Element.everything.read(kAXFocusedUIElementAttribute) as? Element }
                guard let front = NSWorkspace.shared.frontmostApplication else { throw NoAnswer() }
                return try Element.app(front.processIdentifier).read(kAXFocusedUIElementAttribute) as? Element
            },
            focusedApp: {
                waitForOthers(isOwnKeyboard)
                let app = isOwnKeyboard() ? nil : Element.everything.element(kAXFocusedApplicationAttribute)?.node.owner
                return app ?? NSWorkspace.shared.frontmostApplication.map(Owner.init)
            })
    }

    /// After the bar gave up the keyboard, macOS needs a moment to give it to the app in front. If that takes longer than
    /// this, the bar is what is read, and then nothing is typed.
    private static func waitForOthers(_ isOwnKeyboard: () -> Bool) {
        let own = ProcessInfo.processInfo.processIdentifier
        for _ in 0..<10 {
            guard !isOwnKeyboard(), NSWorkspace.shared.frontmostApplication?.processIdentifier != own,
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
            let reading = readNow(start, end: end)
            Task { @MainActor in
                // The person hid an app in the meantime. What was read may be from it.
                guard version == hidden.version else { return read(check, reply: reply) }
                reply(reading)
            }
        }
    }

    /// Asks the other app and waits for its answer, so never call it on the main thread.
    nonisolated func readNow(_ start: CGPoint?, end: CGPoint?, withContext: Bool = true) -> ControlReading {
        guard finder.isAllowed() else { return .nothing }
        guard let start else { return readFocus(withContext) }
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
            of: element, isFocus: false, to: to, endIdentity: endIdentity, withContext: withContext, isHidden: hidden.contains)
    }

    nonisolated private func readFocus(_ withContext: Bool) -> ControlReading {
        let app = finder.focusedApp()
        guard !hidden.contains(app) else { return .hidden }
        guard let element = try? finder.focused() as Element?? else { return .nothing }
        guard let element else {
            // The app answered, and nothing in it has the keyboard. Keys still go to that app.
            guard let app else { return .nothing }
            return ControlReading(
                at: Place(found: false, app: app.name, bundle: app.bundle, own: app.isMaximus),
                identity: ControlIdentity(process: app.process, element: nil))
        }
        guard !isHidden(element) else { return .hidden }
        return Self.reading(of: element, isFocus: true, withContext: withContext, isHidden: hidden.contains)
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

    /// `isFocus` is true for the control that has the keyboard, and false for one under a point.
    nonisolated static func reading(
        of element: Element, isFocus: Bool, to: Place? = nil, endIdentity: ControlIdentity? = nil, withContext: Bool = true,
        isHidden: @escaping (Owner?) -> Bool = { _ in false }
    ) -> ControlReading {
        let control = element.control
        let window = control.window
        let place = control.place
        var isComplete = true
        func attempt(_ read: () throws -> String?) -> String? {
            do { return try read() } catch {
                isComplete = false
                return nil
            }
        }
        let title = attempt { try window?.text(kAXTitleAttribute) }
        let value = attempt { try control.readOpenText() }
        return ControlReading(
            at: place, to: to, window: title, value: value,
            browserUI: BrowserParts.isBrowser(place.bundle) ? control.rolesUpward.flatMap(BrowserParts.isOwnPart) : nil,
            identity: control.identity, endIdentity: endIdentity,
            // Return in a message can send it, so for the focused control the message counts too.
            context: withContext && (isFocus || control.isPressable)
                ? window.map { WindowReader.context($0, isComplete: isComplete, isHidden: isHidden) } ?? [] : [])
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

    private static let buttons: Set<String> = [
        "button", "menu item", "check box", "radio button", "switch", "toggle", "pop up button", "menu button", "menu bar item",
        "disclosure triangle", "close button", "minimize button", "zoom button", "full screen button",
    ]
    /// A click there selects something or puts the cursor there, and does no more.
    private static let calm: Set<String> = [
        "row", "outline row", "cell", "list item", "tree item", "text field", "search field", "text area", "combo box", "slider",
        "scroll bar", "splitter", "value indicator", "title bar", "window", "scroll area", "list", "table", "outline", "canvas",
        "layout area", "layout item", "browser", "grid", "split group",
    ]
    /// A mouse that comes up on it could do something. A page can make a button of a group, a picture or plain words.
    static func isClickable(_ words: String) -> Bool { !calm.contains(words) }
    /// Files, links, tabs, title bars and much else come along with the mouse. Buttons do not.
    static func isDraggable(_ words: String) -> Bool { !buttons.contains(words) }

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

struct NoAnswer: Error {}

struct RealNode: AccessibleNode {
    let ax: AXUIElement

    func read(_ name: String) throws -> Any? {
        var value: CFTypeRef?
        switch AXUIElementCopyAttributeValue(ax, name as CFString, &value) {
        case .success: return Self.readable(value)
        case .noValue, .attributeUnsupported: return nil
        default: throw NoAnswer()
        }
    }

    private static func readable(_ value: CFTypeRef?) -> Any? {
        guard let value else { return nil }
        if CFGetTypeID(value) == AXUIElementGetTypeID() { return Element(value as! AXUIElement) }
        // Swift lets any list pass for a list of controls, so each entry is looked at.
        if let list = value as? [AnyObject], list.allSatisfy({ CFGetTypeID($0) == AXUIElementGetTypeID() }) {
            return list.map { Element($0 as! AXUIElement) }
        }
        return value
    }

    var owner: Owner? {
        var pid: pid_t = 0
        guard AXUIElementGetPid(ax, &pid) == .success else { return nil }
        let app = NSRunningApplication(processIdentifier: pid)
        return app.map(Owner.init)
            ?? Owner(name: "", bundle: nil, isMaximus: pid == ProcessInfo.processInfo.processIdentifier, process: pid)
    }

    var id: AnyHashable { AnyHashable(ax) }

    var isSecureInputOn: Bool { IsSecureEventInputEnabled() }
}

struct Element {
    let node: any AccessibleNode

    init(_ node: any AccessibleNode) { self.node = node }
    init(_ ax: AXUIElement) { node = RealNode(ax: ax) }

    static func at(_ point: CGPoint) -> Element? {
        var found: AXUIElement?
        let everything = patient(AXUIElementCreateSystemWide())
        guard AXUIElementCopyElementAtPosition(everything, Float(point.x), Float(point.y), &found) == .success else {
            return nil
        }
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
    /// A sheet hangs on the window that it is about.
    var wholeWindow: Element {
        var top = self
        for _ in 0..<4 {
            guard ["AXSheet", "AXPopover"].contains(top.role), let above = top.element(kAXParentAttribute) else { break }
            top = above.role == "AXWindow" ? above : above.window ?? top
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
        if isPressable, let inside = try (read(kAXChildrenAttribute) as? [Element])?.first(where: { $0.role == "AXStaticText" })?.text(kAXValueAttribute) {
            return inside
        }
        return try text(kAXPlaceholderValueAttribute) ?? text(kAXHelpAttribute) ?? ""
    }

    var openText: String? { try? readOpenText() }

    /// What a text field holds, unless it hides it.
    func readOpenText() throws -> String? {
        guard role.contains("Text") || role == "AXComboBox", role != "AXStaticText", place.secure == false else { return nil }
        return try text(kAXValueAttribute).map(WindowReader.shortened)
    }

    /// Nothing when the app did not answer, which the core treats as a yes.
    private func hidesText(_ isText: Bool) -> Bool? {
        guard !role.isEmpty, let kind = try? read(kAXSubroleAttribute) as? String? else { return nil }
        return kind == "AXSecureTextField" || (isText && node.isSecureInputOn)
    }

    var place: Place {
        guard let owner = node.owner else { return Place(found: false, secure: nil) }
        let isText = role.contains("Text") || role == "AXComboBox"
        // A name that could not be read could have been "Password".
        let label = try? readLabel()
        return Place(
            found: true, label: label ?? "", role: Roles.words(role: role, subrole: subrole),
            secure: label == nil ? nil : hidesText(isText),
            app: owner.name, bundle: owner.bundle, own: owner.isMaximus)
    }
}
