import AppKit
import ApplicationServices
import Carbon.HIToolbox
import Foundation
import MaximusKit

/// Reads the real control under a point, or the focused one, through Accessibility. Reads only: it never presses.
public final class AccessibilityReader: TargetReading, @unchecked Sendable {
    private let queue = DispatchQueue(label: "maximus.accessibility", qos: .userInteractive)
    private let displays: @MainActor (Int) -> CGRect?

    @MainActor public init(displays: @escaping @MainActor (Int) -> CGRect?) { self.displays = displays }

    @MainActor public func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
        guard let display = displays(check.display) else { return reply(.nothing) }
        let start = check.point.map { DisplaySpace.point($0, on: display) }
        let end = check.end.map { DisplaySpace.point($0, on: display) }
        queue.async { [self] in
            let reading = readNow(start, end: end)
            Task { @MainActor in reply(reading) }
        }
    }

    /// Asks the other app and waits for its answer, so never call it on the main thread.
    nonisolated public func readNow(_ start: CGPoint?, end: CGPoint?) -> ControlReading {
        guard AXIsProcessTrusted(), let element = start.map(Element.at) ?? Element.focused() else { return .nothing }
        let control = element.control
        let window = control.window
        return ControlReading(
            at: control.place, to: end.map { Element.at($0)?.control.place ?? Place(found: false) },
            window: window?.string(kAXTitleAttribute), value: control.openText,
            context: control.isPressable ? window.map(WindowReader.context) ?? [] : [])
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

    /// Parts of a control that a point can land on. The control is what they sit in.
    static let parts: Set<String> = ["AXStaticText", "AXImage"]
    static let pressable: Set<String> = [
        "AXButton", "AXMenuItem", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXCell",
        "AXRow", "AXDisclosureTriangle",
    ]
}

struct Element {
    let ax: AXUIElement

    static func at(_ point: CGPoint) -> Element? {
        var found: AXUIElement?
        let everything = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(everything, 0.4)
        guard AXUIElementCopyElementAtPosition(everything, Float(point.x), Float(point.y), &found) == .success else {
            return nil
        }
        return found.map(Element.init)
    }

    static func focused() -> Element? {
        let everything = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(everything, 0.4)
        return Element(ax: everything).element(kAXFocusedUIElementAttribute)
    }

    func value(_ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(ax, name as CFString, &value) == .success ? value : nil
    }
    func string(_ name: String) -> String? {
        (value(name) as? String).flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
    }
    func element(_ name: String) -> Element? {
        guard let value = value(name), CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return Element(ax: value as! AXUIElement)
    }
    var children: [Element] { (value(kAXChildrenAttribute) as? [AXUIElement])?.map(Element.init) ?? [] }
    var role: String { string(kAXRoleAttribute) ?? "" }
    var subrole: String { string(kAXSubroleAttribute) ?? "" }
    var window: Element? { element(kAXWindowAttribute) }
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

    var label: String {
        if let title = string(kAXTitleAttribute) ?? string(kAXDescriptionAttribute) { return title }
        if let title = element(kAXTitleUIElementAttribute)?.string(kAXValueAttribute) { return title }
        if role == "AXStaticText", let text = string(kAXValueAttribute) { return text }
        if isPressable, let inside = children.first(where: { $0.role == "AXStaticText" })?.string(kAXValueAttribute) {
            return inside
        }
        return string(kAXPlaceholderValueAttribute) ?? string(kAXHelpAttribute) ?? ""
    }

    /// What a text field holds, unless it hides it.
    var openText: String? {
        guard role.contains("Text") || role == "AXComboBox", role != "AXStaticText", place.secure == false else { return nil }
        return string(kAXValueAttribute).map(WindowReader.shortened)
    }

    var place: Place {
        var pid: pid_t = 0
        guard AXUIElementGetPid(ax, &pid) == .success else { return Place(found: false) }
        let app = NSRunningApplication(processIdentifier: pid)
        let isText = role.contains("Text") || role == "AXComboBox"
        return Place(
            found: true, label: label, role: Roles.words(role: role, subrole: subrole),
            secure: subrole == "AXSecureTextField" || (isText && IsSecureEventInputEnabled()),
            app: app?.localizedName ?? "", bundle: app?.bundleIdentifier,
            own: pid == ProcessInfo.processInfo.processIdentifier)
    }
}

/// Reads what an approval should say: the filled-in fields of the window the control is in.
enum WindowReader {
    /// A limit on time as well as size, because some windows hold thousands of controls.
    static func context(_ window: Element) -> [Detail] {
        let deadline = Date().addingTimeInterval(0.35)
        var waiting = [window]
        var found: [Detail] = []
        var seen = 0
        while !waiting.isEmpty {
            guard seen < 600, found.count < 40, Date() < deadline else {
                return found + [Detail("Not read", "This window has more in it than Maximus could read in time")]
            }
            let next = waiting.removeFirst()
            seen += 1
            if let detail = detail(next) { found.append(detail) }
            waiting += next.children
        }
        return found
    }

    private static func detail(_ element: Element) -> Detail? {
        guard ["AXTextField", "AXTextArea", "AXComboBox"].contains(element.role), element.subrole != "AXSecureTextField",
            let value = element.string(kAXValueAttribute)
        else { return nil }
        let label = element.label
        return Detail(label.isEmpty || label == value ? "Text" : label, shortened(value))
    }

    /// The core takes events of up to 1 MiB. Text that is cut always says so, and by how much.
    static func shortened(_ text: String) -> String {
        let limit = 8000
        return text.count <= limit ? text : text.prefix(limit) + "... (\(text.count - limit) more characters are not shown)"
    }
}
