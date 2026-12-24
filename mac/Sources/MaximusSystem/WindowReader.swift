import ApplicationServices
import Foundation
import MaximusKit

/// Reads what an approval should say about the window the control is in: its fields, choices, addresses and file names,
/// and all the text of a web page or a dialog.
struct WindowReader {
    /// Every list says this, because some apps show a recipient or an amount in a way that cannot be told apart.
    static let reminder = Detail(
        "Also check",
        "The window itself. Maximus lists fields, choices, addresses, file names and the text of pages and dialogs, and can miss others")

    /// For a part of a menu. A menu can also be about something else, such as an icon on the desktop.
    static let menuNote = Detail("From a menu", "What this is for is not certain. This is the window that the app has in front")

    /// Everything, or nothing at all. Half a list could leave out the very thing that matters.
    /// `value` is what the control itself holds, which may be too long to show, and `control` tells which row it is in.
    static func context(
        _ window: Element, control: Element? = nil, value: String? = nil, within seconds: TimeInterval = longestLook,
        isHidden: @escaping (Owner?) -> Bool = { _ in false }
    ) -> [Detail]? {
        let deadline = Date().addingTimeInterval(seconds)
        // A page can change while it is read, so there is a second try if the first one failed quickly.
        for _ in 0..<2 where !window.node.isSecureInputOn {
            var reader = WindowReader(isHidden: isHidden)
            do {
                let row = try control?.row().map { try Self.words(of: $0, until: deadline, isHidden) } ?? []
                try reader.read(Part(element: window.wholeWindow(), isPage: false), until: deadline)
                let note = try control?.isInMenu() == true ? [menuNote] : []
                return reader.card(note + row, value)
            } catch { continue }
        }
        return nil
    }

    /// Everything in one row of a table or a list. Two rows can have the same buttons, and an app can use a button again for
    /// another row.
    private static func words(of row: Element, until deadline: Date, _ isHidden: @escaping (Owner?) -> Bool) throws -> [Detail] {
        var reader = WindowReader(isHidden: isHidden)
        try reader.read(Part(element: row, isPage: true), until: deadline)
        return reader.found + reader.lists.map { Detail($0.name == "Text" ? "In the row" : $0.name, $0.value) }
    }

    private func card(_ first: [Detail], _ value: String?) -> [Detail] {
        let all = first + found + lists
        return CardText.fitted(all.isEmpty ? [] : all + [Self.reminder], value: value)
    }

    private let isHidden: (Owner?) -> Bool
    private var found: [Detail] = []
    private var text: [String] = []
    private var ticked: [String] = []
    private var unticked: [String] = []
    private var length = 0

    private init(isHidden: @escaping (Owner?) -> Bool) { self.isHidden = isHidden }

    /// Each as one entry, because the core lets nobody approve more than 200.
    private var lists: [Detail] {
        [("Ticked", ticked), ("Not ticked", unticked), ("Text", text)].compactMap { name, lines in
            lines.isEmpty ? nil : Detail(name, lines.joined(separator: "\n"))
        }
    }

    private struct Part {
        let element: Element
        /// Inside a web page or a dialog, where any words can matter.
        var isPage: Bool
        /// The text of the field around it, which is already listed.
        var listed = ""
    }

    /// Nobody would look through more, and it would take too long to read it again every second.
    static let mostParts = 20_000
    /// The core waits 5 seconds for the whole look.
    static let longestLook: TimeInterval = 2
    private static let mostBytes = 10_000_000

    /// From top to bottom, as a person reads. An error if that takes too long.
    private mutating func read(_ whole: Part, until deadline: Date) throws {
        var waiting = [whole]
        var count = 0
        while let part = waiting.popLast() {
            count += 1
            guard count <= Self.mostParts else { throw NoAnswer() }
            waiting += try read(part).reversed()
            guard Date() < deadline, length <= Self.mostBytes else { throw NoAnswer() }
        }
    }

    /// Lists one part, and gives the ones inside it that are still to be read.
    private mutating func read(_ part: Part) throws -> [Part] {
        let element = part.element
        guard !isHidden(element.node.owner) else { throw NoAnswer() }
        let role = try element.read(kAXRoleAttribute) as? String ?? ""
        var inside = part
        inside.isPage = try part.isPage || Self.isPage(element, role)
        guard try list(element, role, &inside) else { return [] }
        guard let children = try element.read(kAXChildrenAttribute) else {
            if inside.isPage { try addText(element, role, inside.listed) }
            return []
        }
        guard let children = children as? [Element] else { throw NoAnswer() }
        if inside.isPage {
            if children.isEmpty || role == "AXStaticText" {
                try addText(element, role, inside.listed)
            } else {
                // A button can hold only a picture. The words inside it are often the same, so they are not repeated.
                let own = try [element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute), element.text(kAXValueAttribute)]
                for words in own.compactMap({ $0 }) where !inside.listed.contains(words) {
                    addText(words)
                    inside.listed += "\n" + words
                }
            }
        }
        return children.map { Part(element: $0, isPage: inside.isPage, listed: inside.listed) }
    }

    private static func isPage(_ element: Element, _ role: String) throws -> Bool {
        if ["AXWebArea", "AXSheet", "AXPopover", "AXDialog"].contains(role) { return true }
        return try role == "AXWindow" && (element.read(kAXSubroleAttribute) as? String)?.contains("Dialog") == true
    }

    /// False when what is inside does not matter any more.
    private mutating func list(_ element: Element, _ role: String, _ part: inout Part) throws -> Bool {
        switch role {
        case "AXTextField", "AXTextArea", "AXComboBox":
            // An error here is not a no: the field could hold a password.
            if try element.read(kAXSubroleAttribute) as? String == "AXSecureTextField" {
                add(Detail(try name(element, or: "Password"), "Not shown, because it is a password field"))
                return false
            }
            let value = try words(element) ?? ""
            guard !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return true }
            let label = try name(element, or: "Text")
            add(Detail(label == value ? "Text" : label, value))
            part.listed += "\n\(label)\n\(value)"
        case "AXPopUpButton", "AXSlider", "AXIncrementor", "AXDateField", "AXTimeField", "AXDateTimeArea", "AXColorWell":
            if let value = try words(element), !value.isEmpty { add(Detail(try name(element, or: "Chosen"), value)) }
            return false
        case "AXCheckBox", "AXRadioButton":
            // A tab is a radio button too.
            guard try element.read(kAXSubroleAttribute) as? String != "AXTabButton" else { return true }
            guard let state = try words(element) else { throw NoAnswer() }
            let label = try name(element, or: "One without a name")
            if state == "0" {
                if role == "AXCheckBox" { unticked.append(label) }
            } else {
                ticked.append(state == "2" ? "\(label) (partly)" : label)
            }
            length += label.utf8.count
            return false
        case _ where Roles.parts.contains(role) || Roles.pressable.contains(role):
            let label = try element.readLabel()
            // An address first: `priya@example.com` could also be the name of a file.
            if Self.isAddress(label) {
                add(Detail("Address here", label))
            } else if Self.isFileName(label) {
                add(Detail("File named here", label))
            }
        default: break
        }
        return true
    }

    private mutating func addText(_ element: Element, _ role: String, _ listed: String) throws {
        let label = try element.readLabel()
        // The name can differ from what is shown: a page can call "$9,000" just "amount".
        let shown = try element.text(kAXValueAttribute) ?? ""
        for words in label == shown ? [label] : [label, shown] where !words.isEmpty && !listed.contains(words) { addText(words) }
    }

    private mutating func addText(_ words: String) {
        text.append(words)
        length += words.utf8.count
    }

    private mutating func add(_ detail: Detail) {
        found.append(detail)
        length += detail.value.utf8.count
    }

    private func name(_ element: Element, or other: String) throws -> String {
        let label = try element.readLabel()
        return label.isEmpty ? other : label
    }

    /// What a control holds, in words.
    private func words(_ element: Element) throws -> String? {
        switch try element.read(kAXValueAttribute) {
        case nil: return nil
        case let text as String: return text
        case let date as Date: return date.formatted(.iso8601)
        case let number as NSNumber: return number.stringValue
        default: throw NoAnswer()
        }
    }

    /// Many mail apps show each recipient as a small label of its own.
    static func isAddress(_ text: String) -> Bool {
        text.count < 200 && text.range(of: #"[^\s@<]+@[^\s@>]+\.[A-Za-z]{2,}"#, options: .regularExpression) != nil
    }

    /// An attachment is only a name on the screen, such as `chart.pdf` under its picture.
    static func isFileName(_ text: String) -> Bool {
        text.count < 200 && text.range(of: #"^[^/\n]*[^/\n.]\.[A-Za-z][A-Za-z0-9]{1,4}$"#, options: .regularExpression) != nil
    }
}
