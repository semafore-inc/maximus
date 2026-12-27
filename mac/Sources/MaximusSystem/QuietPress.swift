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

    /// - Parameter found: what is under the point now. It has to be the very control that was checked.
    static func press(_ found: Element?, expecting: ControlReading) -> QuietEnd {
        guard let control = found?.control, let identity = control.identity, identity == expecting.identity,
            roles.contains(control.role), (try? control.node.actions())?.contains(kAXPressAction as String) == true,
            let node = ((control.node as? KnownNode)?.node ?? control.node) as? any PressableNode
        else { return .notPossible }
        return node.press()
    }
}
