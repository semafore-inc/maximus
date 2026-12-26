import ApplicationServices
import Foundation

/// A web page often has a paragraph in its text field, or a hint over the field that it hides from Accessibility. What is
/// hit there is a group, although the person sees nothing but the field.
extension Element {
    private static let fields: Set<String> = ["AXTextArea", "AXTextField"]
    /// What a field can hold that is no control of its own.
    private static let plainParts: Set<String> = ["AXGroup", "AXList"]
    private static let mostSteps = 10
    private static let mostParts = 200
    private static let longestLook: TimeInterval = 0.2

    /// The one text field that a group belongs to at this point. Nothing if a group was not hit, or if it is not certain.
    func textField(at point: CGPoint) -> Element? {
        guard role == "AXGroup" else { return nil }
        let until = Date().addingTimeInterval(Self.longestLook)
        do { return try fieldAbove() ?? fieldInside(point, until: until) } catch { return nil }
    }

    /// The field that it is in. A part that can be pressed does something else than the field.
    private func fieldAbove() throws -> Element? {
        var next: Element? = self
        for _ in 0..<Self.mostSteps {
            guard let element = next, let role = try element.read(kAXRoleAttribute) as? String else { return nil }
            if Self.fields.contains(role) { return element }
            guard Self.plainParts.contains(role), try !element.node.actions().contains(kAXPressAction) else { return nil }
            next = try element.read(kAXParentAttribute) as? Element
        }
        return nil
    }

    /// The field in it at this point. Whatever lies over that field is no control for Accessibility. That the group itself
    /// can be pressed does not matter, because it gets every click in the field as well.
    private func fieldInside(_ point: CGPoint, until: Date) throws -> Element? {
        var waiting = try read(kAXChildrenAttribute) as? [Element] ?? []
        var (found, seen): (Element?, Int) = (nil, 0)
        while let element = waiting.popLast() {
            seen += 1
            guard seen <= Self.mostParts, Date() < until else { throw TooMuch() }
            guard let frame = try element.frame(), frame.isEmpty || frame.contains(point) else { continue }
            let role = try element.read(kAXRoleAttribute) as? String ?? ""
            if frame.contains(point), Roles.pressable.contains(role) { return nil }
            guard Self.fields.contains(role), frame.contains(point) else {
                waiting += try element.read(kAXChildrenAttribute) as? [Element] ?? []
                continue
            }
            guard found == nil else { return nil }
            found = element
        }
        return found
    }
}
