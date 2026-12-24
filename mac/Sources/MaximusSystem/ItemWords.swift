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

    /// Nothing if there is too much.
    private static func read(
        _ group: Element, of control: Element, _ most: Int, until deadline: Date, _ isHidden: @escaping (Owner?) -> Bool
    ) throws -> WindowReader? {
        var reader = WindowReader(isHidden: isHidden, item: control)
        do { try reader.read(group, isPage: true, most: most, until: deadline) } catch is TooMuch { return nil }
        return reader
    }
}
