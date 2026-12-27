import ApplicationServices
import Foundation
import MaximusKit

/// The words right around a control, which tell the person which item it is for. They only help to read the card: every
/// other word of the window is on it as well, so a change anywhere asks again.
enum ItemWords {
    /// More than this is no single item.
    private static let mostParts = 300
    static let lists: Set<String> = ["AXTable", "AXOutline", "AXList", "AXGrid"]
    /// Each of these holds more than one item.
    static let areas = lists.union(["AXBrowser", "AXScrollArea", "AXSplitGroup"])

    static let fields: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox"]

    static func of(_ control: Element, until deadline: Date, isHidden: @escaping (Owner?) -> Bool) throws -> [Detail] {
        if let row = try control.row() {
            return try read(row, of: control, mostParts, until: deadline, isHidden)?.details(textAs: "In the row") ?? []
        }
        guard try !control.isInMenu() else { return [] }
        var (next, left) = (control, mostParts)
        // The nearest group with words that are no names of buttons.
        while let group = try next.read(kAXParentAttribute) as? Element, let role = try group.read(kAXRoleAttribute) as? String,
            role != "AXWindow", !areas.contains(role), try !WindowReader.isPage(group, role),
            let found = try read(group, of: control, left, until: deadline, isHidden)
        {
            if found.hasOwnWords { return found.details(textAs: "Around it") }
            (next, left) = (group, left - found.parts)
        }
        return []
    }

    /// What is right around a control, such as the files that go out with a message, and which groups were climbed.
    struct Around {
        var details: [Detail]?
        /// The role of each group, and how many parts it has. Nothing of what is on the screen.
        var climbed: [String] = []
    }

    /// The largest group with few parts, read to its end. It has to hold a button for a field, and a field for a
    /// button. Without that it is only a frame around the control, and says nothing about what goes out with it.
    static func around(_ control: Element, until deadline: Date, isHidden: @escaping (Owner?) -> Bool) throws -> Around {
        var around = Around()
        let control = Answers().keeping(control)
        let isField = try fields.contains(control.read(kAXRoleAttribute) as? String ?? "")
        let wanted = isField ? Roles.pressable : fields
        var (inner, largest, parts, isWhole) = (control, Element?.none, 0, false)
        guard try count(control, but: nil, wanted, &parts, &isWhole, deadline) else { return around }
        while let group = try inner.read(kAXParentAttribute) as? Element, let role = try group.read(kAXRoleAttribute) as? String,
            role != "AXWindow", !areas.contains(role), try !WindowReader.isPage(group, role)
        {
            let isSmall = try count(group, but: inner, wanted, &parts, &isWhole, deadline)
            around.climbed.append("\(role) \(isSmall ? "\(parts)" : "too many")")
            guard isSmall else { break }
            (inner, largest) = (group, group)
        }
        guard let largest, isWhole else { return around }
        var reader = WindowReader(isHidden: isHidden)
        do { try reader.read(largest, isPage: true, most: mostParts, until: deadline) } catch is TooMuch { return around }
        around.details = reader.entries
        return around
    }

    /// Adds the parts of `group`, but not again what is in `inner`. False if that is too much.
    private static func count(
        _ group: Element, but inner: Element?, _ wanted: Set<String>, _ parts: inout Int, _ isWhole: inout Bool, _ deadline: Date
    ) throws -> Bool {
        var waiting = [group]
        while let next = waiting.popLast()?.asked {
            parts += 1
            guard parts <= mostParts else { return false }
            guard Date() < deadline else { throw TooLong() }
            isWhole = try isWhole || wanted.contains(next.read(kAXRoleAttribute) as? String ?? "")
            guard let children = try next.read(kAXChildrenAttribute) else { continue }
            guard let children = children as? [Element] else { throw NoAnswer() }
            waiting += children.filter { $0.node.id != inner?.node.id }
        }
        return true
    }

    /// Nothing if there is too much.
    private static func read(
        _ group: Element, of control: Element, _ most: Int, until deadline: Date, _ isHidden: @escaping (Owner?) -> Bool
    ) throws -> WindowReader? {
        var reader = WindowReader(isHidden: isHidden, item: control)
        do { try reader.read(group, isPage: true, most: most, until: deadline) } catch is TooMuch { return nil }
        return reader
    }
}
