import ApplicationServices
import Foundation
import MaximusKit

/// How a press went that the control's own app was asked to do.
enum QuietEnd: Sendable, Equatable {
    case done
    /// The app did not answer in time. A button that opens a sheet often answers only when that closes, so it may be pressed.
    case unsure
    /// Nothing happened. The mouse can still do it.
    case notPossible
}

/// A control whose app can be asked to press it. `RealNode` asks macOS; tests count.
protocol PressableNode: AccessibleNode {
    func press() -> QuietEnd
}

extension RealNode: PressableNode {
    func press() -> QuietEnd {
        switch AXUIElementPerformAction(ax, kAXPressAction as CFString) {
        case .success: .done
        case .cannotComplete: .unsure
        default: .notPossible
        }
    }
}

/// "Keep focus on your app": a click that the control's own app does itself, through Accessibility. No event is sent, so the
/// pointer does not move, no app comes to the front, and the keyboard stays where it is.
enum QuietPress {
    /// Only where a press is all that a click does. A click in a field or a list also moves the keyboard or what is chosen,
    /// and a menu that opens holds its app until it closes.
    static let roles: Set<String> = ["AXButton", "AXCheckBox", "AXRadioButton", "AXDisclosureTriangle", "AXLink"]

    /// No window is this deep. Past it, nobody knows what the control is in.
    static let deepest = 100

    /// Whether the control is part of a web page, in a browser or in an app that shows one. Nothing if a part of the window
    /// did not answer.
    ///
    /// A browser answers a press on a link or a button of a page with success, whether or not the page did anything: the
    /// page decides that in its own code, and often only for a real click. So success proves nothing there.
    static func isInPage(_ control: Element) -> Bool? {
        var next: Element? = control
        for _ in 0..<deepest {
            guard let element = next else { return false }
            do {
                guard let role = try element.read(kAXRoleAttribute) as? String else { return nil }
                if role == "AXWebArea" { return true }
                if role == "AXWindow" || role == "AXApplication" { return false }
                // Nothing above it is the top, which is not the same as no answer.
                next = try element.read(kAXParentAttribute) as? Element
            } catch {
                return nil
            }
        }
        return nil
    }

    /// - Parameter found: what is under the point now. It has to be the very control that was checked.
    /// - Returns: `notPossible` without a press for a control of a web page, so that the mouse does it, once. Pressing first
    ///   and clicking when nothing seems to change would do twice whatever did answer, only late.
    static func press(_ found: Element?, expecting: ControlReading) -> QuietEnd {
        guard let control = found?.control, let identity = control.identity, identity == expecting.identity,
            roles.contains(control.role), (try? control.node.actions())?.contains(kAXPressAction as String) == true,
            isInPage(control) == false,
            let node = ((control.node as? KnownNode)?.node ?? control.node) as? any PressableNode
        else { return .notPossible }
        return node.press()
    }
}
